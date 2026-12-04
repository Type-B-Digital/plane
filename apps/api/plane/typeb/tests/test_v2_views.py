# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Saved views in the v2 API, read-only, at the paths and shapes Plane's MCP server and SDK use."""

import pytest
from django.utils import timezone

from plane.db.models import IssueView, ProjectMember, State, WorkspaceMember
from plane.tests.factories import UserFactory
from plane.typeb.api.saved_views import READ_ONLY
from plane.typeb.tests.helpers import ADMIN, GUEST, MEMBER, client_for

PRIVATE, PUBLIC = 0, 1


@pytest.fixture
def members(setup):
    for name, role in (("admin", ADMIN), ("member", MEMBER), ("guest", GUEST), ("other_member", MEMBER)):
        WorkspaceMember.objects.create(workspace=setup.workspace, member=setup.users[name], role=role)


def make_view(setup, owner, project="project", access=PUBLIC, **fields):
    return IssueView.objects.create(
        workspace=setup.workspace,
        project=getattr(setup, project) if project else None,
        owned_by=setup.users[owner],
        access=access,
        **{"name": "View", **fields},
    )


def project_url(setup, view=None, project=None):
    project = project or setup.project
    base = f"/api/v2/workspaces/{setup.workspace.slug}/projects/{project.id}/views/"
    return base + (f"{view.id}/" if view else "")


def workspace_url(setup, view=None):
    base = f"/api/v2/workspaces/{setup.workspace.slug}/views/"
    return base + (f"{view.id}/" if view else "")


def names(response):
    return sorted(row["name"] for row in response.json()["data"])


@pytest.mark.unit
@pytest.mark.django_db
class TestProjectViews:
    def test_lists_public_views_and_the_callers_own(self, setup):
        make_view(setup, "admin", name="Public")
        make_view(setup, "admin", access=PRIVATE, name="Admin's private")
        make_view(setup, "member", access=PRIVATE, name="Mine")
        make_view(setup, "admin", project="other_project", name="Elsewhere")
        make_view(setup, "admin", project=None, name="Workspace view")

        response = setup.clients["member"].get(project_url(setup))

        assert response.status_code == 200
        body = response.json()
        assert names(response) == ["Mine", "Public"]
        assert body["pagination"] == {"style": "offset"}
        assert (body["total_count"], body["next"], body["previous"]) == (2, None, None)

    def test_a_view_carries_its_filters_as_pql(self, setup):
        state = State.objects.create(
            project=setup.project, workspace=setup.workspace, name="Doing", group="started", color="#000"
        )
        view = make_view(
            setup,
            "admin",
            name="Urgent work",
            rich_filters={"and": [{"state_id__in": [str(state.id)]}, {"priority": "urgent"}]},
            display_filters={"layout": "list"},
        )

        response = setup.clients["member"].get(project_url(setup, view))

        assert response.status_code == 200
        body = response.json()
        assert body["pql_filters"] == {"stripped": f'state IN ("{state.id}") AND priority = "urgent"'}
        assert (body["id"], body["name"], body["access"]) == (str(view.id), "Urgent work", PUBLIC)
        assert body["owned_by_id"] == str(setup.users["admin"].id)
        assert body["project_id"] == str(setup.project.id)
        assert body["display_filters"]["layout"] == "list"
        assert "pql_filters_error" not in body

    def test_says_when_filters_cannot_be_written_as_pql(self, setup):
        view = make_view(setup, "admin", rich_filters={"customproperty_1__in": ["x"]})

        body = setup.clients["member"].get(project_url(setup, view)).json()

        assert body["pql_filters"] is None
        assert "customproperty_1" in body["pql_filters_error"]

    def test_a_view_without_filters_has_an_empty_query(self, setup):
        view = make_view(setup, "admin")

        assert setup.clients["member"].get(project_url(setup, view)).json()["pql_filters"] == {"stripped": ""}

    def test_returns_only_the_fields_asked_for(self, setup):
        make_view(setup, "admin", name="A")

        response = setup.clients["member"].get(project_url(setup), {"fields": "name,pql_filters,owned_by_id"})

        assert set(response.json()["data"][0]) == {"id", "name", "pql_filters", "owned_by_id"}
        bad = setup.clients["member"].get(project_url(setup), {"fields": "name,colour"})
        assert bad.status_code == 400
        assert bad.json()["code"] == "invalid_request"
        assert "colour" in bad.json()["detail"]

    def test_pages_by_offset_and_by_cursor(self, setup):
        for name in ("A", "B", "C"):
            make_view(setup, "admin", name=name)
        client = setup.clients["member"]

        first = client.get(project_url(setup), {"order_by": "name", "per_page": 2}).json()
        second = client.get(project_url(setup), {"order_by": "name", "per_page": 2, "offset": 2}).json()
        by_cursor = client.get(project_url(setup), {"order_by": "name", "per_page": 2, "paginate": "cursor"}).json()
        last = client.get(
            project_url(setup), {"order_by": "name", "per_page": 2, "paginate": "cursor", "cursor": "2"}
        ).json()

        assert [row["name"] for row in first["data"]] == ["A", "B"]
        assert (first["next"], first["total_count"]) == (2, 3)
        assert [row["name"] for row in second["data"]] == ["C"]
        assert (second["next"], second["previous"]) == (None, 0)
        assert by_cursor["pagination"] == {"style": "cursor"}
        assert (by_cursor["has_more"], by_cursor["next_cursor"]) == (True, "2")
        assert [row["name"] for row in last["data"]] == ["C"]
        assert (last["has_more"], last["next_cursor"]) == (False, None)
        assert "total_count" not in client.get(project_url(setup), {"count": "false"}).json()

    def test_filters_and_orders(self, setup):
        make_view(setup, "admin", name="Bugs", is_locked=True)
        make_view(setup, "member", name="Bug triage", access=PRIVATE)
        make_view(setup, "admin", name="Roadmap")
        client = setup.clients["member"]

        assert names(client.get(project_url(setup), {"name": "bug"})) == ["Bug triage", "Bugs"]
        assert names(client.get(project_url(setup), {"access": "0"})) == ["Bug triage"]
        assert names(client.get(project_url(setup), {"is_locked": "true"})) == ["Bugs"]
        owner = str(setup.users["admin"].id)
        assert names(client.get(project_url(setup), {"owned_by_id": owner})) == ["Bugs", "Roadmap"]
        ordered = client.get(project_url(setup), {"order_by": "-name"}).json()["data"]
        assert [row["name"] for row in ordered] == ["Roadmap", "Bugs", "Bug triage"]
        for params in ({"order_by": "colour"}, {"access": "2"}, {"per_page": "500"}, {"owned_by_id": "me"}):
            assert client.get(project_url(setup), params).status_code == 400

    def test_private_views_of_others_and_other_projects_views_are_not_found(self, setup):
        private = make_view(setup, "admin", access=PRIVATE)
        elsewhere = make_view(setup, "admin", project="other_project")

        for view in (private, elsewhere):
            response = setup.clients["member"].get(project_url(setup, view))
            assert response.status_code == 404
            assert response.json()["code"] == "not_found"

    def test_restricted_guests_see_only_their_own_views(self, setup):
        setup.project.guest_view_all_features = False
        setup.project.save()
        make_view(setup, "admin", name="Public")
        make_view(setup, "guest", name="Guest's")

        assert names(setup.clients["guest"].get(project_url(setup))) == ["Guest's"]

        setup.project.guest_view_all_features = True
        setup.project.save()
        assert names(setup.clients["guest"].get(project_url(setup))) == ["Guest's", "Public"]

    def test_non_members_and_archived_projects_get_nothing(self, setup):
        view = make_view(setup, "admin")

        assert setup.clients["member"].get(project_url(setup, project=setup.other_project)).status_code == 403
        setup.project.archived_at = timezone.now()
        setup.project.save()
        assert setup.clients["admin"].get(project_url(setup, view)).status_code == 404

    def test_views_cannot_be_created_changed_or_deleted(self, setup):
        view = make_view(setup, "admin", name="Keep")
        client = setup.clients["admin"]

        responses = [
            client.post(project_url(setup), {"name": "New"}, format="json"),
            client.patch(project_url(setup, view), {"name": "Changed"}, format="json"),
            client.delete(project_url(setup, view)),
        ]

        for response in responses:
            assert response.status_code == 405
            assert response.json()["detail"] == READ_ONLY
        view.refresh_from_db()
        assert (view.name, view.deleted_at) == ("Keep", None)
        assert IssueView.objects.count() == 1


@pytest.mark.unit
@pytest.mark.django_db
class TestWorkspaceViews:
    def test_lists_public_workspace_views_and_the_callers_own(self, setup, members):
        make_view(setup, "admin", project=None, name="Everyone's")
        make_view(setup, "admin", project=None, access=PRIVATE, name="Admin's private")
        make_view(setup, "member", project=None, access=PRIVATE, name="Mine")
        make_view(setup, "admin", name="A project view")

        response = setup.clients["member"].get(workspace_url(setup))

        assert response.status_code == 200
        assert names(response) == ["Everyone's", "Mine"]
        assert response.json()["data"][0]["project_id"] is None

    def test_gets_one(self, setup, members):
        view = make_view(setup, "admin", project=None, rich_filters={"priority__in": ["high"]})

        body = setup.clients["member"].get(workspace_url(setup, view)).json()

        assert body["pql_filters"] == {"stripped": 'priority IN ("high")'}
        project_view = make_view(setup, "admin")
        assert setup.clients["member"].get(workspace_url(setup, project_view)).status_code == 404

    def test_workspace_guests_see_only_their_own(self, setup, members):
        make_view(setup, "admin", project=None, name="Everyone's")
        make_view(setup, "guest", project=None, name="Guest's")

        assert names(setup.clients["guest"].get(workspace_url(setup))) == ["Guest's"]

    def test_non_members_get_nothing(self, setup, members):
        outsider = UserFactory()
        ProjectMember.objects.create(project=setup.project, workspace=setup.workspace, member=outsider, role=MEMBER)

        assert client_for(outsider).get(workspace_url(setup)).status_code == 403

    def test_read_only(self, setup, members):
        view = make_view(setup, "admin", project=None)
        client = setup.clients["admin"]

        assert client.post(workspace_url(setup), {"name": "New"}, format="json").status_code == 405
        assert client.patch(workspace_url(setup, view), {"name": "x"}, format="json").status_code == 405
        assert client.delete(workspace_url(setup, view)).status_code == 405
