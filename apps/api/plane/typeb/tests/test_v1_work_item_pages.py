# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Work item page links in the v1 API, at the paths and shapes Plane's MCP server and SDK use."""

from unittest import mock
from uuid import uuid4

import pytest
from django.utils import timezone

from plane.bgtasks.deletion_task import soft_delete_related_objects
from plane.db.models import Page, ProjectPage
from plane.typeb.models import WorkItemPageLink
from plane.typeb.tests.helpers import make_page, make_work_item


@pytest.fixture(autouse=True)
def no_celery():
    with mock.patch("celery.app.task.Task.delay"):
        yield


def url(setup, work_item, link_or_page_id=None):
    base = f"/api/v1/workspaces/{setup.workspace.slug}/projects/{work_item.project_id}/work-items/{work_item.id}/pages/"
    return base + (f"{link_or_page_id}/" if link_or_page_id else "")


def link(setup, work_item, page):
    return WorkItemPageLink.objects.create(issue=work_item, page=page, project=setup.project)


@pytest.mark.unit
@pytest.mark.django_db
class TestAttach:
    def test_links_a_page(self, setup):
        member = setup.users["member"]
        work_item = make_work_item(setup, member)
        page = make_page(setup, setup.users["admin"], name="Spec", description_html="<p>Body</p>")

        response = setup.clients["member"].post(url(setup, work_item), {"page_id": str(page.id)}, format="json")

        assert response.status_code == 201
        body = response.json()
        stored = WorkItemPageLink.objects.get(issue=work_item, page=page)
        assert body["id"] == str(stored.id)
        assert stored.created_by_id == member.id
        assert (body["issue"], body["project"], body["workspace"], body["created_by"]) == (
            str(work_item.id),
            str(setup.project.id),
            str(setup.workspace.id),
            str(member.id),
        )
        assert body["page"]["id"] == str(page.id)
        assert body["page"]["name"] == "Spec"
        assert body["page"]["description_html"] == "<p>Body</p>"
        assert body["page"]["is_global"] is False

    def test_linking_again_returns_the_existing_link(self, setup):
        work_item = make_work_item(setup, setup.users["admin"])
        page = make_page(setup, setup.users["admin"])
        client = setup.clients["member"]

        first = client.post(url(setup, work_item), {"page_id": str(page.id)}, format="json")
        again = client.post(url(setup, work_item), {"page_id": str(page.id)}, format="json")

        assert (first.status_code, again.status_code) == (201, 200)
        assert again.json()["id"] == first.json()["id"]
        assert WorkItemPageLink.objects.filter(issue=work_item).count() == 1

    def test_a_page_can_be_linked_again_after_unlinking(self, setup):
        work_item = make_work_item(setup, setup.users["admin"])
        page = make_page(setup, setup.users["admin"])
        link(setup, work_item, page).delete()

        response = setup.clients["member"].post(url(setup, work_item), {"page_id": str(page.id)}, format="json")

        assert response.status_code == 201

    def test_only_pages_of_this_project_the_user_can_see(self, setup):
        work_item = make_work_item(setup, setup.users["admin"])
        elsewhere = make_page(setup, setup.users["admin"], project=setup.other_project)
        private = make_page(setup, setup.users["admin"], access=Page.PRIVATE_ACCESS)
        client = setup.clients["member"]

        for page_id in (elsewhere.id, private.id, uuid4()):
            response = client.post(url(setup, work_item), {"page_id": str(page_id)}, format="json")
            assert response.status_code == 400, page_id
        assert client.post(url(setup, work_item), {"page_id": "nope"}, format="json").status_code == 400
        assert client.post(url(setup, work_item), {}, format="json").status_code == 400
        assert not WorkItemPageLink.objects.exists()

    def test_guests_cannot_link(self, setup):
        work_item = make_work_item(setup, setup.users["guest"])
        page = make_page(setup, setup.users["guest"])

        response = setup.clients["guest"].post(url(setup, work_item), {"page_id": str(page.id)}, format="json")

        assert response.status_code == 403

    def test_the_work_item_must_be_in_the_project(self, setup):
        page = make_page(setup, setup.users["admin"])
        elsewhere = make_work_item(setup, setup.users["admin"], project=setup.other_project)
        wrong_project_url = url(setup, elsewhere).replace(str(setup.other_project.id), str(setup.project.id))

        response = setup.clients["admin"].post(wrong_project_url, {"page_id": str(page.id)}, format="json")

        assert response.status_code == 404


@pytest.mark.unit
@pytest.mark.django_db
class TestList:
    def test_lists_links_to_pages_the_user_can_see(self, setup):
        member, admin = setup.users["member"], setup.users["admin"]
        work_item = make_work_item(setup, admin)
        public = link(setup, work_item, make_page(setup, admin, name="Public"))
        own_private = link(setup, work_item, make_page(setup, member, access=Page.PRIVATE_ACCESS))
        archived = link(setup, work_item, make_page(setup, admin, archived_at=timezone.now().date()))
        link(setup, work_item, make_page(setup, admin, access=Page.PRIVATE_ACCESS))
        link(setup, make_work_item(setup, admin), make_page(setup, admin))

        response = setup.clients["member"].get(url(setup, work_item))

        assert response.status_code == 200
        body = response.json()
        assert {row["id"] for row in body["results"]} == {str(public.id), str(own_private.id), str(archived.id)}
        for key in ("total_count", "next_cursor", "prev_cursor", "next_page_results", "count", "total_results"):
            assert key in body
        row = next(row for row in body["results"] if row["id"] == str(public.id))
        assert row["page"]["name"] == "Public"
        assert "description_html" not in row["page"]

    def test_hides_pages_removed_from_the_project(self, setup):
        work_item = make_work_item(setup, setup.users["admin"])
        page = make_page(setup, setup.users["admin"])
        link(setup, work_item, page)
        ProjectPage.objects.filter(page=page).delete()

        response = setup.clients["admin"].get(url(setup, work_item))

        assert response.json()["results"] == []

    def test_orders_by_creation(self, setup):
        work_item = make_work_item(setup, setup.users["admin"])
        older = link(setup, work_item, make_page(setup, setup.users["admin"]))
        newer = link(setup, work_item, make_page(setup, setup.users["admin"]))
        client = setup.clients["admin"]

        def ids(query=""):
            return [row["id"] for row in client.get(url(setup, work_item) + query).json()["results"]]

        assert ids() == [str(newer.id), str(older.id)]
        assert ids("?order_by=created_at") == [str(older.id), str(newer.id)]

    def test_guests_see_their_own_work_items_and_pages_only(self, setup):
        guest, admin = setup.users["guest"], setup.users["admin"]
        own_item = make_work_item(setup, guest)
        own_page = link(setup, own_item, make_page(setup, guest))
        link(setup, own_item, make_page(setup, admin))
        other_item = make_work_item(setup, admin)
        link(setup, other_item, make_page(setup, guest))
        client = setup.clients["guest"]

        assert [row["id"] for row in client.get(url(setup, own_item)).json()["results"]] == [str(own_page.id)]
        assert client.get(url(setup, other_item)).status_code == 404

    def test_non_members_get_nothing(self, setup):
        work_item = make_work_item(setup, setup.users["admin"])
        outsider = setup.other_project

        response = setup.clients["member"].get(url(setup, work_item).replace(str(setup.project.id), str(outsider.id)))

        assert response.status_code == 403


@pytest.mark.unit
@pytest.mark.django_db
class TestLinkDetail:
    def test_gets_a_link_by_link_id_or_page_id(self, setup):
        work_item = make_work_item(setup, setup.users["admin"])
        page = make_page(setup, setup.users["admin"], description_html="<p>Body</p>")
        page_link = link(setup, work_item, page)
        client = setup.clients["member"]

        by_link = client.get(url(setup, work_item, page_link.id))
        by_page = client.get(url(setup, work_item, page.id))

        assert (by_link.status_code, by_page.status_code) == (200, 200)
        assert by_link.json() == by_page.json()
        assert by_link.json()["page"]["description_html"] == "<p>Body</p>"
        assert client.get(url(setup, make_work_item(setup, setup.users["admin"]), page.id)).status_code == 404

    def test_unlinks_without_touching_the_page(self, setup):
        work_item = make_work_item(setup, setup.users["admin"])
        page = make_page(setup, setup.users["admin"])
        page_link = link(setup, work_item, page)

        response = setup.clients["member"].delete(url(setup, work_item, page.id))

        assert response.status_code == 204
        assert not WorkItemPageLink.objects.filter(pk=page_link.pk).exists()
        assert WorkItemPageLink.all_objects.get(pk=page_link.pk).deleted_at is not None
        assert Page.objects.filter(pk=page.pk).exists()

    def test_links_to_hidden_pages_cannot_be_read_or_removed(self, setup):
        work_item = make_work_item(setup, setup.users["admin"])
        private_link = link(setup, work_item, make_page(setup, setup.users["admin"], access=Page.PRIVATE_ACCESS))
        client = setup.clients["member"]

        assert client.get(url(setup, work_item, private_link.id)).status_code == 404
        assert client.delete(url(setup, work_item, private_link.id)).status_code == 404
        assert WorkItemPageLink.objects.filter(pk=private_link.pk).exists()

    def test_guests_cannot_unlink(self, setup):
        work_item = make_work_item(setup, setup.users["guest"])
        page_link = link(setup, work_item, make_page(setup, setup.users["guest"]))

        response = setup.clients["guest"].delete(url(setup, work_item, page_link.id))

        assert response.status_code == 403
        assert WorkItemPageLink.objects.filter(pk=page_link.pk).exists()


@pytest.mark.unit
@pytest.mark.django_db
class TestDeletionCascade:
    @pytest.mark.parametrize("deleted", ["page", "issue"])
    def test_deleting_the_page_or_work_item_removes_its_links(self, setup, deleted):
        work_item = make_work_item(setup, setup.users["admin"])
        page = make_page(setup, setup.users["admin"])
        page_link = link(setup, work_item, page)
        target = page if deleted == "page" else work_item

        target.delete()
        soft_delete_related_objects("db", deleted, target.pk)

        assert not WorkItemPageLink.objects.filter(pk=page_link.pk).exists()
