# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import base64
import json
from types import SimpleNamespace
from unittest import mock
from uuid import uuid4

import pytest
import requests
from django.utils import timezone
from rest_framework.test import APIClient

from plane.db.models import Page, ProjectMember, ProjectPage
from plane.db.models.api import APIToken
from plane.tests.factories import ProjectFactory, UserFactory, WorkspaceFactory
from plane.typeb import live

STRONG_SECRET = "a-strong-test-secret-that-is-long-enough"
ADMIN, MEMBER, GUEST = 20, 15, 5


@pytest.fixture(autouse=True)
def no_celery():
    with mock.patch("celery.app.task.Task.delay"):
        yield


@pytest.fixture
def tasks():
    with (
        mock.patch("plane.typeb.api.views.page_transaction") as page_transaction,
        mock.patch("plane.typeb.api.views.track_page_version") as track_page_version,
    ):
        yield SimpleNamespace(page_transaction=page_transaction, track_page_version=track_page_version)


@pytest.fixture
def no_live(monkeypatch):
    monkeypatch.delenv("TYPEB_LIVE_URL", raising=False)
    monkeypatch.setenv("LIVE_SERVER_SECRET_KEY", STRONG_SECRET)


@pytest.fixture
def with_live(monkeypatch):
    monkeypatch.setenv("TYPEB_LIVE_URL", "http://live:3000/live/")
    monkeypatch.setenv("LIVE_SERVER_SECRET_KEY", STRONG_SECRET)


def client_for(user):
    token = APIToken.objects.create(user=user, label="test", token=f"plane_api_{uuid4().hex}")
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=token.token)
    return client


@pytest.fixture
def setup(db):
    admin = UserFactory()
    workspace = WorkspaceFactory(owner=admin)
    project = ProjectFactory(workspace=workspace, identifier="PG")
    other_project = ProjectFactory(workspace=workspace, identifier="OT")
    users = {"admin": admin, "member": UserFactory(), "guest": UserFactory(), "other_member": UserFactory()}
    for name, role in (("admin", ADMIN), ("member", MEMBER), ("guest", GUEST), ("other_member", MEMBER)):
        ProjectMember.objects.create(project=project, workspace=workspace, member=users[name], role=role)
    ProjectMember.objects.create(project=other_project, workspace=workspace, member=admin, role=ADMIN)
    base = f"/api/v1/workspaces/{workspace.slug}/projects/{project.id}/pages/"
    return SimpleNamespace(
        workspace=workspace,
        project=project,
        other_project=other_project,
        users=users,
        clients={name: client_for(user) for name, user in users.items()},
        url=lambda page=None, suffix="": base + (f"{page.id}/" if page else "") + suffix,
    )


def make_page(setup, owner, project=None, **fields):
    page = Page.objects.create(workspace=setup.workspace, owned_by=owner, **{"name": "Page", **fields})
    ProjectPage.objects.create(workspace=setup.workspace, project=project or setup.project, page=page)
    return page


@pytest.mark.unit
@pytest.mark.django_db
class TestListPages:
    def test_lists_what_the_user_may_see(self, setup):
        member = setup.users["member"]
        public = make_page(setup, setup.users["admin"], name="Public")
        own_private = make_page(setup, member, name="Mine", access=Page.PRIVATE_ACCESS)
        make_page(setup, setup.users["admin"], name="Admin's private", access=Page.PRIVATE_ACCESS)
        make_page(setup, setup.users["admin"], name="Archived", archived_at=timezone.now().date())
        make_page(setup, setup.users["admin"], project=setup.other_project, name="Elsewhere")

        response = setup.clients["member"].get(setup.url())

        assert response.status_code == 200
        body = response.json()
        assert {row["id"] for row in body["results"]} == {str(public.id), str(own_private.id)}
        for key in ("total_count", "next_cursor", "prev_cursor", "next_page_results", "count", "total_results"):
            assert key in body
        assert "description_html" not in body["results"][0]

    def test_filters(self, setup):
        admin = setup.users["admin"]
        make_page(setup, admin, name="Roadmap notes")
        private = make_page(setup, admin, name="Draft", access=Page.PRIVATE_ACCESS)
        archived = make_page(setup, admin, name="Old roadmap", archived_at=timezone.now().date())
        client = setup.clients["admin"]

        def names(query):
            return {row["name"] for row in client.get(setup.url() + query).json()["results"]}

        assert names("?type=private") == {private.name}
        assert names("?type=archived") == {archived.name}
        assert names("?search=ROADMAP") == {"Roadmap notes"}
        assert names("?type=shared") == set()
        assert client.get(setup.url() + "?type=mine").status_code == 400

    def test_guests_see_only_their_own_pages(self, setup):
        make_page(setup, setup.users["admin"], name="Team page")
        own = make_page(setup, setup.users["guest"], name="Guest page")

        response = setup.clients["guest"].get(setup.url())

        assert [row["id"] for row in response.json()["results"]] == [str(own.id)]

    def test_paginates_twenty_by_default(self, setup):
        for n in range(21):
            make_page(setup, setup.users["admin"], name=f"Page {n}")

        body = setup.clients["admin"].get(setup.url()).json()

        assert len(body["results"]) == 20
        assert body["next_page_results"] is True


@pytest.mark.unit
@pytest.mark.django_db
class TestCreatePage:
    def test_creates_a_page_in_the_project(self, setup, tasks):
        parent = make_page(setup, setup.users["admin"], name="Parent")

        response = setup.clients["member"].post(
            setup.url(),
            {
                "name": "Spec",
                "description_html": "<p>Hello</p><script>alert(1)</script>",
                "access": 1,
                "parent_id": str(parent.id),
                "external_id": "doc-1",
                "external_source": "notion",
            },
            format="json",
        )

        assert response.status_code == 201, response.json()
        body = response.json()
        page = Page.objects.get(pk=body["id"])
        assert body["name"] == "Spec"
        assert "<script>" not in body["description_html"]
        assert body["access"] == 1
        assert body["parent_id"] == str(parent.id)
        assert body["projects"] == [str(setup.project.id)]
        assert body["workspace"] == str(setup.workspace.id)
        assert body["collection_id"] is None
        assert page.owned_by == setup.users["member"]
        assert page.description_binary is None
        tasks.page_transaction.delay.assert_called_once()

    def test_rejects_bad_input(self, setup, tasks):
        client = setup.clients["admin"]
        elsewhere = make_page(setup, setup.users["admin"], project=setup.other_project)
        make_page(setup, setup.users["admin"], external_id="doc-1", external_source="notion")

        assert client.post(setup.url(), {"description_html": "<p>x</p>"}, format="json").status_code == 400
        collection = client.post(setup.url(), {"name": "x", "collection_id": str(uuid4())}, format="json")
        assert collection.status_code == 400
        assert "collection_id" in collection.json()
        parent = client.post(setup.url(), {"name": "x", "parent_id": str(elsewhere.id)}, format="json")
        assert parent.status_code == 400
        duplicate = client.post(
            setup.url(), {"name": "x", "external_id": "doc-1", "external_source": "notion"}, format="json"
        )
        assert duplicate.status_code == 409

    def test_guests_cannot_create(self, setup, tasks):
        assert setup.clients["guest"].post(setup.url(), {"name": "x"}, format="json").status_code == 403


@pytest.mark.unit
@pytest.mark.django_db
class TestRetrievePage:
    def test_returns_the_page(self, setup):
        page = make_page(
            setup, setup.users["member"], name="Mine", access=Page.PRIVATE_ACCESS, description_html="<p>Body</p>"
        )

        response = setup.clients["member"].get(setup.url(page))

        assert response.status_code == 200
        assert response.json()["description_html"] == "<p>Body</p>"
        assert response.json()["is_locked"] is False

    def test_hides_other_peoples_private_pages_and_other_projects(self, setup):
        private = make_page(setup, setup.users["admin"], access=Page.PRIVATE_ACCESS)
        elsewhere = make_page(setup, setup.users["member"], project=setup.other_project)
        client = setup.clients["member"]

        assert client.get(setup.url(private)).status_code == 403
        assert client.get(setup.url(elsewhere)).status_code == 403


def live_response(html="<p>From live</p>", binary=b"new-yjs-state"):
    return mock.Mock(
        status_code=200,
        json=lambda: {
            "description_binary": base64.b64encode(binary).decode(),
            "description_html": html,
            "description_json": {"type": "doc"},
        },
    )


@pytest.mark.unit
@pytest.mark.django_db
class TestUpdatePage:
    def test_never_opened_page_is_written_directly_without_live(self, setup, tasks, no_live):
        page = make_page(setup, setup.users["member"], name="Draft", description_html="<p>Old</p>")

        response = setup.clients["member"].put(
            setup.url(page), {"name": "Final", "description_html": "<p>New</p>"}, format="json"
        )

        assert response.status_code == 200, response.json()
        page.refresh_from_db()
        assert (page.name, page.description_html, page.description_binary) == ("Final", "<p>New</p>", None)
        tasks.page_transaction.delay.assert_called_once()
        tasks.track_page_version.delay.assert_not_called()

    def test_opened_page_needs_live_for_content_but_not_for_other_fields(self, setup, tasks, no_live):
        page = make_page(setup, setup.users["member"], description_binary=b"state")
        client = setup.clients["member"]

        blocked = client.patch(setup.url(page), {"description_html": "<p>New</p>"}, format="json")
        assert blocked.status_code == 503
        assert "TYPEB_LIVE_URL" in blocked.json()["error"]

        assert client.patch(setup.url(page), {"color": "#ff0000"}, format="json").status_code == 200
        page.refresh_from_db()
        assert page.color == "#ff0000"

    def test_content_goes_through_live_and_its_result_is_saved(self, setup, tasks, with_live):
        page = make_page(
            setup, setup.users["member"], name="Spec", description_html="<p>Old</p>", description_binary=b"old-state"
        )

        with mock.patch("plane.typeb.live.requests.post", return_value=live_response()) as post:
            response = setup.clients["member"].patch(
                setup.url(page), {"name": "Spec v2", "description_html": "<p>New</p>"}, format="json"
            )

        assert response.status_code == 200, response.json()
        assert response.json()["description_html"] == "<p>From live</p>"
        page.refresh_from_db()
        assert bytes(page.description_binary) == b"new-yjs-state"
        assert page.description_json == {"type": "doc"}
        assert page.name == "Spec v2"

        url = post.call_args.args[0]
        sent = json.loads(post.call_args.kwargs["data"])
        headers = post.call_args.kwargs["headers"]
        assert url == f"http://live:3000/live/typeb/pages/{page.id}/content/"
        assert headers["live-server-secret-key"] == STRONG_SECRET
        assert headers["Content-Type"] == live.PAGE_CONTENT_MEDIA_TYPE
        assert sent["current"] == {
            "description_binary": base64.b64encode(b"old-state").decode(),
            "description_html": "<p>Old</p>",
            "name": "Spec",
        }
        assert (sent["description_html"], sent["name"]) == ("<p>New</p>", "Spec v2")
        tasks.page_transaction.delay.assert_called_once()
        tasks.track_page_version.delay.assert_called_once()

    def test_live_failure_changes_nothing(self, setup, tasks, with_live):
        page = make_page(setup, setup.users["member"], name="Spec", description_binary=b"old-state")

        with mock.patch("plane.typeb.live.requests.post", side_effect=requests.ConnectionError("down")):
            response = setup.clients["member"].patch(
                setup.url(page), {"name": "Renamed", "color": "#000000"}, format="json"
            )

        assert response.status_code == 502
        page.refresh_from_db()
        assert (page.name, page.color) == ("Spec", "")

    def test_lock_rules(self, setup, tasks, no_live):
        page = make_page(setup, setup.users["member"], name="Locked", is_locked=True)
        other = setup.clients["other_member"]
        owner = setup.clients["member"]

        locked = owner.patch(setup.url(page), {"name": "x"}, format="json")
        assert locked.status_code == 400
        assert locked.json()["error_code"] == 4701
        assert other.patch(setup.url(page), {"is_locked": False}, format="json").status_code == 403

        unlocked = owner.patch(setup.url(page), {"is_locked": False, "name": "Open"}, format="json")
        assert unlocked.status_code == 200
        page.refresh_from_db()
        assert (page.is_locked, page.name) == (False, "Open")

    def test_archived_pages_and_access_changes(self, setup, tasks, no_live):
        archived = make_page(setup, setup.users["member"], archived_at=timezone.now().date())
        public = make_page(setup, setup.users["member"])

        assert setup.clients["member"].patch(setup.url(archived), {"name": "x"}, format="json").status_code == 400
        assert setup.clients["admin"].patch(setup.url(public), {"access": 1}, format="json").status_code == 403
        assert setup.clients["member"].patch(setup.url(public), {"access": 1}, format="json").status_code == 200


@pytest.mark.unit
@pytest.mark.django_db
class TestArchiveAndDeletePage:
    def test_archive_restore_and_delete(self, setup, tasks):
        member = setup.users["member"]
        page = make_page(setup, member, name="Parent")
        child = make_page(setup, member, name="Child", parent=page)
        owner = setup.clients["member"]

        assert owner.delete(setup.url(page)).status_code == 400
        assert setup.clients["other_member"].post(setup.url(page, "archive/")).status_code == 403

        assert owner.post(setup.url(page, "archive/")).status_code == 204
        child.refresh_from_db()
        assert child.archived_at is not None
        assert owner.delete(setup.url(child, "archive/")).status_code == 400

        assert owner.delete(setup.url(page, "archive/")).status_code == 204
        child.refresh_from_db()
        assert child.archived_at is None

        assert owner.post(setup.url(page, "archive/")).status_code == 204
        assert owner.delete(setup.url(page)).status_code == 204
        assert not Page.objects.filter(pk=page.id).exists()
        child.refresh_from_db()
        assert child.parent_id is None


@pytest.mark.unit
class TestLiveClient:
    def test_configuration(self, monkeypatch):
        monkeypatch.delenv("TYPEB_LIVE_URL", raising=False)
        monkeypatch.setenv("LIVE_SERVER_SECRET_KEY", STRONG_SECRET)
        assert "TYPEB_LIVE_URL" in live.configuration_problem()

        monkeypatch.setenv("TYPEB_LIVE_URL", "http://live:3000/live")
        for weak in ("", "change-this-key-on-deployment", "secret-key", "too-short"):
            monkeypatch.setenv("LIVE_SERVER_SECRET_KEY", weak)
            assert "LIVE_SERVER_SECRET_KEY" in live.configuration_problem()

        monkeypatch.setenv("LIVE_SERVER_SECRET_KEY", STRONG_SECRET)
        assert live.is_configured()

    def test_unexpected_responses_are_errors(self, with_live):
        page = SimpleNamespace(id=uuid4(), description_binary=None, description_html="<p></p>", name="P")
        for response in (mock.Mock(status_code=401, text="Unauthorized"), mock.Mock(status_code=200, json=dict)):
            with mock.patch("plane.typeb.live.requests.post", return_value=response):
                with pytest.raises(live.LiveServiceError) as raised:
                    live.replace_page_content(
                        page=page, workspace_slug="ws", project_id=uuid4(), user_id=uuid4(), name="Q"
                    )
            assert raised.value.status_code == 502
