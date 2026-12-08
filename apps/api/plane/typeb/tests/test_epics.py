# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Epics: turning them on (project features, or the MCP server's `workitem_type resolve name=Epic`), epics as work
items in the v1 API and PQL (the MCP server's epic recipe), the web app's epic endpoints, the v1 epics API at Plane's
documented paths, and epic progress."""

from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from unittest import mock

import pytest
from django.utils import timezone

from plane.bgtasks.issue_activities_task import issue_activity as run_issue_activity
from plane.db.models import Issue, IssueActivity, IssueType, ProjectUserProperty, State
from plane.typeb.epics import EPIC_LOGO, EPIC_TYPE_NAME, enable_epics
from plane.typeb.models import EpicUserProperty
from plane.typeb.tests.helpers import make_work_item
from plane.typeb.tests.test_work_item_types import DOCUMENTED_FIELDS, add_type, types_on

pytestmark = [pytest.mark.unit, pytest.mark.django_db]


@pytest.fixture(autouse=True)
def delay():
    """Background tasks are recorded instead of sent."""
    with mock.patch("celery.app.task.Task.delay") as delay:
        yield delay


# Plane's v1 cursor pagination envelope (developers.plane.so, List epics).
PAGINATION_KEYS = {"next_cursor", "prev_cursor", "next_page_results", "prev_page_results", "count", "results"}


def epics_on(kinds):
    return enable_epics(kinds.project.id)


def make_epic(kinds, name="Epic one", **fields):
    return make_work_item(kinds, kinds.users["admin"], name=name, type=epics_on(kinds), **fields)


def states(kinds):
    project = kinds.project
    return {
        group: State.objects.create(project=project, name=group.title(), color="#000", group=group)
        for group in ("unstarted", "started", "completed", "cancelled")
    }


class TestTurningEpicsOn:
    def test_features_turn_epics_on_and_off(self, kinds):
        response = kinds.clients["admin"].patch(kinds.v1("features/"), {"epics": True}, format="json")
        assert response.status_code == 200
        assert response.json()["epics"] is True
        epic_type = IssueType.objects.get(project_issue_types__project=kinds.project, is_epic=True)
        assert (epic_type.name, epic_type.is_active, epic_type.logo_props) == (EPIC_TYPE_NAME, True, EPIC_LOGO)

        response = kinds.clients["admin"].patch(kinds.v1("features/"), {"epics": False}, format="json")
        assert response.json()["epics"] is False
        epic_type.refresh_from_db()
        assert epic_type.is_active is False

    def test_members_cant_turn_epics_on(self, kinds):
        response = kinds.clients["member"].patch(kinds.v1("features/"), {"epics": True}, format="json")
        assert response.status_code == 403

    def test_creating_the_epic_type_turns_epics_on_without_types(self, kinds):
        # What `workitem_type resolve name=Epic` does when the project has no type of that name.
        response = kinds.clients["admin"].post(kinds.v1("work-item-types/"), {"name": "Epic"}, format="json")
        assert response.status_code == 201, response.json()
        body = response.json()
        assert set(body) == DOCUMENTED_FIELDS
        assert (body["name"], body["is_epic"], body["is_default"]) == ("Epic", True, False)
        again = kinds.clients["admin"].post(kinds.v1("work-item-types/"), {"name": "epic"}, format="json")
        assert again.status_code == 200
        assert again.json()["id"] == body["id"]
        assert kinds.clients["member"].get(kinds.v1("features/")).json()["epics"] is True

    def test_the_epic_type_is_listed_so_resolve_finds_it(self, kinds):
        epic_type = epics_on(kinds)
        listed = kinds.clients["guest"].get(kinds.v1("work-item-types/")).json()
        assert [(row["id"], row["name"], row["is_epic"]) for row in listed] == [(str(epic_type.id), "Epic", True)]

    def test_the_epic_type_keeps_its_name_and_flag_and_isnt_a_default(self, kinds):
        types_on(kinds)
        epic_type = epics_on(kinds)
        url = kinds.v1(f"work-item-types/{epic_type.id}/")
        for body in ({"name": "Initiative"}, {"is_default": True}, {"is_epic": False}):
            assert kinds.clients["admin"].patch(url, body, format="json").status_code == 400
        bug = add_type(kinds.project, "Bug")
        response = kinds.clients["admin"].patch(
            kinds.v1(f"work-item-types/{bug.id}/"), {"is_epic": True}, format="json"
        )
        assert response.status_code == 400


class TestEpicsAsWorkItems:
    """The MCP server's recipe: a work item with the epic type is an epic; children have it as parent."""

    def test_create_an_epic_with_the_type_id(self, kinds):
        epic_type = epics_on(kinds)
        response = kinds.clients["member"].post(
            kinds.v1("work-items/"), {"name": "Launch", "type_id": str(epic_type.id)}, format="json"
        )
        assert response.status_code == 201, response.json()
        assert response.json()["type_id"] == str(epic_type.id)

    def test_create_an_epic_with_types_on(self, kinds):
        types_on(kinds)
        epic_type = epics_on(kinds)
        response = kinds.clients["member"].post(
            kinds.v1("work-items/"), {"name": "Launch", "type_id": str(epic_type.id)}, format="json"
        )
        assert response.status_code == 201
        assert response.json()["type_id"] == str(epic_type.id)

    def test_epics_off_refuses_the_epic_type(self, kinds):
        epic_type = epics_on(kinds)
        IssueType.objects.filter(pk=epic_type.pk).update(is_active=False)
        response = kinds.clients["member"].post(
            kinds.v1("work-items/"), {"name": "Launch", "type_id": str(epic_type.id)}, format="json"
        )
        assert response.status_code == 400

    def test_an_epic_cant_have_a_parent(self, kinds):
        epic_type = epics_on(kinds)
        parent = make_work_item(kinds, kinds.users["admin"])
        response = kinds.clients["member"].post(
            kinds.v1("work-items/"),
            {"name": "Launch", "type_id": str(epic_type.id), "parent": str(parent.id)},
            format="json",
        )
        assert response.status_code == 400

    def test_pql_lists_epics_and_their_children(self, kinds):
        epic = make_epic(kinds, name="Launch")
        make_work_item(kinds, kinds.users["admin"], name="Child", parent=epic)
        make_work_item(kinds, kinds.users["admin"], name="Unrelated")
        client = kinds.clients["member"]

        by_type = client.get(kinds.v1("work-items/"), {"pql": f'type = "{epic.type_id}"'}).json()["results"]
        assert [row["name"] for row in by_type] == ["Launch"]
        assert [row["name"] for row in client.get(kinds.v1("work-items/"), {"pql": "isEpic()"}).json()["results"]] == [
            "Launch"
        ]
        identifier = f"{kinds.project.identifier}-{epic.sequence_id}"
        children = client.get(kinds.v1("work-items/"), {"pql": f'childOf("{identifier}")'}).json()["results"]
        assert [row["name"] for row in children] == ["Child"]

    def test_bulk_edit_cant_make_epics(self, kinds, django_capture_on_commit_callbacks):
        epic_type = epics_on(kinds)
        work_item = make_work_item(kinds, kinds.users["admin"])
        with django_capture_on_commit_callbacks(execute=True):
            response = kinds.app_clients["member"].post(
                kinds.app("bulk-operation-issues/"),
                {"issue_ids": [str(work_item.id)], "properties": {"type_id": str(epic_type.id)}},
                format="json",
            )
        assert response.status_code == 400


class TestAppEpics:
    def test_epics_list_has_only_epics_and_the_work_items_list_none(self, kinds):
        epic = make_epic(kinds, name="Launch")
        make_work_item(kinds, kinds.users["admin"], name="Task")
        client = kinds.app_clients["member"]

        epics = client.get(kinds.app("epics/"))
        assert epics.status_code == 200, epics.json()
        assert [row["id"] for row in epics.json()["results"]] == [str(epic.id)]
        work_items = client.get(kinds.app("issues/")).json()["results"]
        assert [row["name"] for row in work_items] == ["Task"]
        # The work item itself is still a work item.
        assert client.get(kinds.app(f"issues/{epic.id}/")).status_code == 200

    def test_create_an_epic(self, kinds):
        epic_type = epics_on(kinds)
        response = kinds.app_clients["member"].post(kinds.app("epics/"), {"name": "Launch"}, format="json")
        assert response.status_code == 201, response.json()
        assert Issue.objects.get(pk=response.json()["id"]).type_id == epic_type.id

    def test_create_needs_epics_on(self, kinds):
        response = kinds.app_clients["member"].post(kinds.app("epics/"), {"name": "Launch"}, format="json")
        assert response.status_code == 400

    def test_the_work_item_modal_can_create_an_epic(self, kinds):
        # The web app's epic modal posts to issues/ with the epic type.
        epic_type = epics_on(kinds)
        response = kinds.app_clients["member"].post(
            kinds.app("issues/"), {"name": "Launch", "type_id": str(epic_type.id)}, format="json"
        )
        assert response.status_code == 201
        assert response.json()["type_id"] == str(epic_type.id)

    def test_epic_routes_refuse_work_items(self, kinds):
        epics_on(kinds)
        work_item = make_work_item(kinds, kinds.users["admin"])
        client = kinds.app_clients["member"]
        for path in (f"epics/{work_item.id}/", f"epics/{work_item.id}/issues/", f"epics/{work_item.id}/comments/"):
            assert client.get(kinds.app(path)).status_code == 404, path

    def test_retrieve_and_update_an_epic(self, kinds):
        epic = make_epic(kinds)
        client = kinds.app_clients["member"]
        assert client.get(kinds.app(f"epics/{epic.id}/")).json()["id"] == str(epic.id)
        with mock.patch("plane.app.views.issue.base.issue_activity"):
            response = client.patch(kinds.app(f"epics/{epic.id}/"), {"name": "Renamed"}, format="json")
        assert response.status_code == 204
        epic.refresh_from_db()
        assert epic.name == "Renamed"

    def test_add_and_list_work_items(self, kinds):
        epic = make_epic(kinds)
        children = [make_work_item(kinds, kinds.users["admin"], name=f"Child {n}") for n in range(2)]
        client = kinds.app_clients["member"]
        response = client.post(
            kinds.app(f"epics/{epic.id}/issues/"), {"sub_issue_ids": [str(c.id) for c in children]}, format="json"
        )
        assert response.status_code == 200, response.json()
        assert set(Issue.objects.filter(parent=epic).values_list("name", flat=True)) == {"Child 0", "Child 1"}
        listed = client.get(kinds.app(f"epics/{epic.id}/issues/")).json()
        assert {row["name"] for row in listed["sub_issues"]} == {"Child 0", "Child 1"}

    def test_epics_cant_be_added_as_work_items(self, kinds):
        epic = make_epic(kinds)
        other = make_epic(kinds, name="Other")
        response = kinds.app_clients["member"].post(
            kinds.app(f"epics/{epic.id}/issues/"), {"sub_issue_ids": [str(other.id)]}, format="json"
        )
        assert response.status_code == 400

    def test_progress_counts_work_items_by_state_group(self, kinds):
        epic = make_epic(kinds)
        groups = states(kinds)
        yesterday = timezone.localdate() - timedelta(days=1)
        make_work_item(kinds, kinds.users["admin"], parent=epic, state=groups["completed"])
        make_work_item(kinds, kinds.users["admin"], parent=epic, state=groups["started"], target_date=yesterday)
        make_work_item(kinds, kinds.users["admin"], parent=epic, state=groups["cancelled"])
        grandchild_parent = make_work_item(kinds, kinds.users["admin"], parent=epic, state=groups["unstarted"])
        make_work_item(kinds, kinds.users["admin"], parent=grandchild_parent, state=groups["completed"])

        response = kinds.app_clients["member"].get(kinds.app(f"epics/{epic.id}/analytics/"))
        assert response.status_code == 200
        assert response.json() == {
            "backlog_issues": 0,
            "unstarted_issues": 1,
            "started_issues": 1,
            "completed_issues": 1,
            "cancelled_issues": 1,
            "overdue_issues": 1,
        }

    def test_activity_takes_the_epic_activity_types(self, kinds):
        epic = make_epic(kinds)
        IssueActivity.objects.create(
            issue=epic, project=kinds.project, workspace=kinds.workspace, verb="updated", field="name"
        )
        response = kinds.app_clients["member"].get(
            kinds.app(f"epics/{epic.id}/history/"), {"activity_type": "epic-property"}
        )
        assert response.status_code == 200
        assert [row["field"] for row in response.json()] == ["name"]

    def test_deleting_an_epic_keeps_its_work_items(self, kinds):
        epic = make_epic(kinds)
        child = make_work_item(kinds, kinds.users["admin"], parent=epic)
        with mock.patch("plane.app.views.issue.base.issue_activity"):
            response = kinds.app_clients["admin"].delete(kinds.app(f"epics/{epic.id}/"))
        assert response.status_code == 204
        child.refresh_from_db()
        assert child.deleted_at is None and child.parent_id is None

    def test_a_member_cant_delete_someone_elses_epic(self, kinds):
        epic = make_epic(kinds)
        child = make_work_item(kinds, kinds.users["admin"], parent=epic)
        response = kinds.app_clients["member"].delete(kinds.app(f"epics/{epic.id}/"))
        assert response.status_code == 403
        child.refresh_from_db()
        assert child.parent_id == epic.id

    def test_turning_epics_on_and_off(self, kinds):
        assert kinds.app_clients["member"].post(kinds.app("epics/enable/")).status_code == 403
        response = kinds.app_clients["admin"].post(kinds.app("epics/enable/"))
        assert response.status_code == 200
        assert response.json()["is_epic"] is True
        response = kinds.app_clients["admin"].delete(kinds.app("epics/enable/"))
        assert response.json()["is_active"] is False

    def test_epic_display_settings_are_kept_apart(self, kinds):
        client = kinds.app_clients["member"]
        response = client.get(f"/api/workspaces/{kinds.slug}/projects/{kinds.project.id}/epics-user-properties/")
        assert response.status_code == 200
        assert response.json()["display_filters"]["layout"] == "list"
        assert response.json()["display_filters"]["sub_issue"] is False
        client.patch(
            f"/api/workspaces/{kinds.slug}/projects/{kinds.project.id}/epics-user-properties/",
            {"display_filters": {"layout": "list", "group_by": "state"}},
            format="json",
        )
        assert EpicUserProperty.objects.get(user=kinds.users["member"]).display_filters["group_by"] == "state"
        assert not ProjectUserProperty.objects.filter(
            user=kinds.users["member"], display_filters__group_by="state"
        ).exists()


class TestV1Epics:
    def test_list_is_paginated_and_has_only_epics(self, kinds):
        epic = make_epic(kinds)
        make_work_item(kinds, kinds.users["admin"], name="Task")
        response = kinds.clients["member"].get(kinds.v1("epics/"))
        assert response.status_code == 200
        assert PAGINATION_KEYS <= set(response.json())
        assert [row["id"] for row in response.json()["results"]] == [str(epic.id)]

    def test_create_retrieve_update(self, kinds):
        epic_type = epics_on(kinds)
        created = kinds.clients["member"].post(kinds.v1("epics/"), {"name": "Launch"}, format="json")
        assert created.status_code == 201, created.json()
        body = created.json()
        assert body["type_id"] == str(epic_type.id)
        epic_id = body["id"]
        assert kinds.clients["member"].get(kinds.v1(f"epics/{epic_id}/")).json()["name"] == "Launch"
        updated = kinds.clients["member"].patch(kinds.v1(f"epics/{epic_id}/"), {"priority": "high"}, format="json")
        assert updated.status_code == 200
        assert updated.json()["priority"] == "high"

    def test_create_needs_epics_on(self, kinds):
        assert kinds.clients["member"].post(kinds.v1("epics/"), {"name": "Launch"}, format="json").status_code == 400

    def test_work_items_arent_epics(self, kinds):
        epics_on(kinds)
        work_item = make_work_item(kinds, kinds.users["admin"])
        assert kinds.clients["member"].get(kinds.v1(f"epics/{work_item.id}/")).status_code == 404

    def test_add_and_list_work_items(self, kinds):
        epic = make_epic(kinds)
        children = [make_work_item(kinds, kinds.users["admin"], name=f"Child {n}") for n in range(2)]
        with (
            mock.patch(
                "plane.typeb.api.epics.issue_activity",
                **{"delay.side_effect": lambda **kwargs: run_issue_activity(**kwargs)},
            ),
            mock.patch("plane.bgtasks.issue_activities_task.notifications"),
        ):
            response = kinds.clients["member"].post(
                kinds.v1(f"epics/{epic.id}/issues/"), {"work_item_ids": [str(c.id) for c in children]}, format="json"
            )
        assert response.status_code == 200, response.json()
        assert isinstance(response.json(), list)
        assert {row["parent"] for row in response.json()} == {str(epic.id)}
        assert IssueActivity.objects.filter(issue__in=children, field="parent").count() == 2
        listed = kinds.clients["member"].get(kinds.v1(f"epics/{epic.id}/issues/")).json()
        assert PAGINATION_KEYS <= set(listed)
        assert {row["name"] for row in listed["results"]} == {"Child 0", "Child 1"}

    def test_delete_keeps_work_items(self, kinds):
        epic = make_epic(kinds)
        child = make_work_item(kinds, kinds.users["admin"], parent=epic)
        assert kinds.clients["member"].delete(kinds.v1(f"epics/{epic.id}/")).status_code == 403
        child.refresh_from_db()
        assert child.parent_id == epic.id
        assert kinds.clients["admin"].delete(kinds.v1(f"epics/{epic.id}/")).status_code == 204
        child.refresh_from_db()
        assert child.deleted_at is None and child.parent_id is None


@pytest.fixture
def cascade():
    """Plane's soft delete cascade, run at once (the delay fixture records background tasks instead): deleting a work
    item soft-deletes its children."""
    from plane.bgtasks.deletion_task import soft_delete_related_objects

    with mock.patch(
        "plane.db.mixins.soft_delete_related_objects.delay",
        side_effect=lambda *args, **kwargs: soft_delete_related_objects(*args, **kwargs),
    ):
        yield


def assert_released(epic, child):
    child.refresh_from_db()
    assert child.deleted_at is None and child.parent_id is None
    assert Issue.all_objects.get(pk=epic.pk).deleted_at is not None
    activity = IssueActivity.objects.get(issue=child, field="parent")
    assert (activity.old_identifier, activity.new_identifier, activity.new_value) == (epic.id, None, "")


class TestDeletingAnEpicOnEveryRoute:
    def test_plane_deletes_a_parents_children(self, kinds, cascade):
        # What the release prevents: an ordinary parent takes its children with it.
        parent = make_work_item(kinds, kinds.users["admin"])
        child = make_work_item(kinds, kinds.users["admin"], parent=parent)
        with mock.patch("plane.app.views.issue.base.issue_activity"):
            assert kinds.app_clients["admin"].delete(kinds.app(f"issues/{parent.id}/")).status_code == 204
        assert Issue.all_objects.get(pk=child.pk).deleted_at is not None

    def test_the_work_item_route_keeps_its_work_items(self, kinds, cascade):
        epic = make_epic(kinds)
        child = make_work_item(kinds, kinds.users["admin"], parent=epic)
        with mock.patch("plane.app.views.issue.base.issue_activity"):
            response = kinds.app_clients["admin"].delete(kinds.app(f"issues/{epic.id}/"))
        assert response.status_code == 204
        assert_released(epic, child)

    def test_the_epic_route_keeps_its_work_items(self, kinds, cascade):
        epic = make_epic(kinds)
        child = make_work_item(kinds, kinds.users["admin"], parent=epic)
        with mock.patch("plane.app.views.issue.base.issue_activity"):
            assert kinds.app_clients["admin"].delete(kinds.app(f"epics/{epic.id}/")).status_code == 204
        assert_released(epic, child)

    def test_the_v1_work_item_route_keeps_its_work_items(self, kinds, cascade):
        # What `workitem delete` calls.
        epic = make_epic(kinds)
        child = make_work_item(kinds, kinds.users["admin"], parent=epic)
        assert kinds.clients["admin"].delete(kinds.v1(f"work-items/{epic.id}/")).status_code == 204
        assert_released(epic, child)

    def test_the_v1_epic_route_keeps_its_work_items(self, kinds, cascade):
        epic = make_epic(kinds)
        child = make_work_item(kinds, kinds.users["admin"], parent=epic)
        assert kinds.clients["admin"].delete(kinds.v1(f"epics/{epic.id}/")).status_code == 204
        assert_released(epic, child)

    def test_bulk_delete_keeps_its_work_items(self, kinds, cascade):
        epic = make_epic(kinds)
        child = make_work_item(kinds, kinds.users["admin"], parent=epic)
        response = kinds.app_clients["admin"].delete(
            kinds.app("bulk-delete-issues/"), {"issue_ids": [str(epic.id)]}, format="json"
        )
        assert response.status_code == 200, response.content
        assert_released(epic, child)

    def test_a_refused_delete_leaves_the_work_items_in_the_epic(self, kinds, cascade):
        epic = make_epic(kinds)
        child = make_work_item(kinds, kinds.users["admin"], parent=epic)
        assert kinds.app_clients["member"].delete(kinds.app(f"issues/{epic.id}/")).status_code == 403
        assert kinds.clients["member"].delete(kinds.v1(f"work-items/{epic.id}/")).status_code == 403
        child.refresh_from_db()
        assert child.parent_id == epic.id
        assert not IssueActivity.objects.filter(issue=child, field="parent").exists()


class TestAnEpicHasNoParent:
    def test_the_app_refuses_a_parent_for_an_epic(self, kinds):
        epic = make_epic(kinds)
        task = make_work_item(kinds, kinds.users["admin"])
        for path in (f"issues/{epic.id}/", f"epics/{epic.id}/"):
            response = kinds.app_clients["admin"].patch(kinds.app(path), {"parent_id": str(task.id)}, format="json")
            assert response.status_code == 400, path
        epic.refresh_from_db()
        assert epic.parent_id is None

    def test_v1_refuses_a_parent_for_an_epic(self, kinds):
        # What `workitem update parent=` calls.
        epic = make_epic(kinds)
        task = make_work_item(kinds, kinds.users["admin"])
        for path in (f"work-items/{epic.id}/", f"epics/{epic.id}/"):
            response = kinds.clients["admin"].patch(kinds.v1(path), {"parent": str(task.id)}, format="json")
            assert response.status_code == 400, path
        epic.refresh_from_db()
        assert epic.parent_id is None

    def test_an_epic_cant_be_its_own_childs_child(self, kinds):
        epic = make_epic(kinds)
        child = make_work_item(kinds, kinds.users["admin"], parent=epic)
        response = kinds.app_clients["admin"].patch(
            kinds.app(f"issues/{epic.id}/"), {"parent_id": str(child.id)}, format="json"
        )
        assert response.status_code == 400

    def test_sub_work_items_refuse_an_epic(self, kinds):
        epic = make_epic(kinds)
        task = make_work_item(kinds, kinds.users["admin"])
        response = kinds.app_clients["admin"].post(
            kinds.app(f"issues/{task.id}/sub-issues/"), {"sub_issue_ids": [str(epic.id)]}, format="json"
        )
        assert response.status_code == 400
        epic.refresh_from_db()
        assert epic.parent_id is None

    def test_a_work_item_still_joins_an_epic(self, kinds):
        epic = make_epic(kinds)
        task = make_work_item(kinds, kinds.users["admin"])
        response = kinds.app_clients["member"].patch(
            kinds.app(f"issues/{task.id}/"), {"parent_id": str(epic.id)}, format="json"
        )
        assert response.status_code == 204, response.content
        task.refresh_from_db()
        assert task.parent_id == epic.id

    def test_search_offers_no_parent_for_an_epic_and_no_epic_as_a_child(self, kinds):
        epic = make_epic(kinds, name="Launch")
        other = make_epic(kinds, name="Other launch")
        task = make_work_item(kinds, kinds.users["admin"], name="Launch checklist")
        client = kinds.app_clients["member"]
        parents = client.get(kinds.app(f"search-issues/?search=Launch&parent=true&issue_id={epic.id}")).json()
        assert parents == []
        children = client.get(kinds.app(f"search-issues/?search=Launch&sub_issue=true&issue_id={epic.id}")).json()
        assert {row["id"] for row in children} == {str(task.id)}
        # A work item may take an epic as its parent.
        parents = client.get(kinds.app(f"search-issues/?search=Launch&parent=true&issue_id={task.id}")).json()
        assert {row["id"] for row in parents} == {str(epic.id), str(other.id)}


class TestEpicsInListsAndAccess:
    def test_an_epics_work_items_are_top_level_in_the_work_items_list(self, kinds):
        epic = make_epic(kinds)
        child = make_work_item(kinds, kinds.users["admin"], name="In the epic", parent=epic)
        task = make_work_item(kinds, kinds.users["admin"], name="Task")
        make_work_item(kinds, kinds.users["admin"], name="Sub-task", parent=task)
        client = kinds.app_clients["member"]
        listed = client.get(kinds.app("issues/?sub_issue=false")).json()["results"]
        assert {row["name"] for row in listed} == {"In the epic", "Task"}
        detailed = client.get(kinds.app("issues-detail/?sub_issue=false")).json()["results"]
        assert {row["id"] for row in detailed} == {str(child.id), str(task.id)}

    def test_archived_epics_are_listed_and_open(self, kinds):
        epic = make_epic(kinds)
        Issue.objects.filter(pk=epic.pk).update(archived_at=timezone.now())
        client = kinds.app_clients["member"]
        listed = client.get(kinds.app("archived-issues/")).json()["results"]
        assert str(epic.id) in {row["id"] for row in listed}
        assert client.get(kinds.app(f"epics/{epic.id}/archive/")).status_code == 200

    def test_a_restricted_guest_cant_read_progress_of_epics_they_cant_open(self, kinds):
        epic = make_epic(kinds)
        response = kinds.app_clients["guest"].get(kinds.app(f"epics/{epic.id}/analytics/"))
        assert response.status_code == 403
        assert kinds.app_clients["member"].get(kinds.app(f"epics/{epic.id}/analytics/")).status_code == 200

    def test_people_outside_the_project_get_403(self, kinds):
        enable_epics(kinds.other_project.id)
        other = f"/api/workspaces/{kinds.slug}/projects/{kinds.other_project.id}/"
        client = kinds.app_clients["member"]
        assert client.post(f"{other}epics/", {"name": "Launch"}, format="json").status_code == 403
        assert client.get(f"{other}epics/list/?issues={kinds.project.id}").status_code == 403

    def test_overdue_counts_by_the_users_date(self, kinds):
        from plane.typeb.epics import user_today

        user = kinds.users["member"]
        noon_utc = datetime(2026, 12, 8, 12, 0, tzinfo=dt_timezone.utc)
        with mock.patch("plane.typeb.epics.timezone.now", return_value=noon_utc):
            user.user_timezone = "Pacific/Kiritimati"  # UTC+14: already the 9th
            assert str(user_today(user)) == "2026-12-09"
            user.user_timezone = "Pacific/Pago_Pago"  # UTC-11: still the 8th
            assert str(user_today(user)) == "2026-12-08"

    def test_adding_work_items_through_v1_sends_webhooks(self, kinds):
        epic = make_epic(kinds)
        children = [make_work_item(kinds, kinds.users["admin"], name=f"Child {n}") for n in range(2)]
        with mock.patch("plane.typeb.api.epics.model_activity") as model_activity:
            response = kinds.clients["member"].post(
                kinds.v1(f"epics/{epic.id}/issues/"), {"work_item_ids": [str(c.id) for c in children]}, format="json"
            )
        assert response.status_code == 200
        sent = {call.kwargs["model_id"] for call in model_activity.delay.call_args_list}
        assert sent == {str(child.id) for child in children}


class TestTheNameEpic:
    def test_a_type_cant_be_renamed_epic(self, kinds):
        types_on(kinds)
        bug = add_type(kinds.project, "Bug")
        response = kinds.clients["admin"].patch(kinds.v1(f"work-item-types/{bug.id}/"), {"name": "epic"}, format="json")
        assert response.status_code == 400
        epic_type = epics_on(kinds)
        response = kinds.clients["admin"].patch(kinds.v1(f"work-item-types/{bug.id}/"), {"name": "Epic"}, format="json")
        assert response.status_code == 409
        assert response.json()["id"] == str(epic_type.id)

    def test_epics_wont_turn_on_beside_a_type_named_epic(self, kinds):
        # A type named "Epic" from before epics: turning epics on would make a second one, and `resolve` could pick
        # either.
        types_on(kinds)
        add_type(kinds.project, "Epic")
        admin, app_admin = kinds.clients["admin"], kinds.app_clients["admin"]
        assert admin.post(kinds.v1("work-item-types/"), {"name": "Epic"}, format="json").status_code == 409
        assert admin.patch(kinds.v1("features/"), {"epics": True}, format="json").status_code == 409
        assert app_admin.post(kinds.app("epics/enable/")).status_code == 409
        assert IssueType.objects.filter(project_issue_types__project=kinds.project, name__iexact="epic").count() == 1
        assert IssueType.objects.filter(project_issue_types__project=kinds.project, is_epic=True).count() == 0
