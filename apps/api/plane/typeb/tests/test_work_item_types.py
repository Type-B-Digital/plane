# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Work item types: the v1 API at Plane's documented paths and shapes (which the MCP server's workitem_type tool
calls), project features, the web app's endpoints, and types on work items (create, change, activity, filter, group,
bulk edit)."""

import json
from types import SimpleNamespace
from unittest import mock

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from plane.bgtasks.issue_activities_task import issue_activity as run_issue_activity
from plane.db.models import Issue, IssueActivity, IssueType, Project, State, WorkspaceMember
from plane.db.models.issue_type import ProjectIssueType
from plane.typeb.tests.helpers import ADMIN, GUEST, MEMBER, make_work_item
from plane.typeb.work_item_types import DEFAULT_LOGO, DEFAULT_TYPE_NAME, enable_work_item_types

pytestmark = [pytest.mark.unit, pytest.mark.django_db]

# The fields of a work item type in Plane's v1 docs (developers.plane.so, Work Item Types): the example response's
# fields plus the object's attributes.
DOCUMENTED_FIELDS = {
    "id",
    "name",
    "description",
    "logo_props",
    "is_epic",
    "is_default",
    "is_active",
    "level",
    "project_ids",
    "workspace",
    "external_source",
    "external_id",
    "created_at",
    "updated_at",
    "deleted_at",
    "created_by",
    "updated_by",
}
# Plane's v1 project features: GET and PATCH .../projects/<id>/features/.
FEATURE_KEYS = {"epics", "modules", "cycles", "views", "pages", "intakes", "work_item_types"}


@pytest.fixture(autouse=True)
def delay():
    """Background tasks are recorded instead of sent."""
    with mock.patch("celery.app.task.Task.delay") as delay:
        yield delay


def session_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def kinds(setup):
    """The test project with workspace memberships, a default state and session clients for the web app's API."""
    roles = {"admin": ADMIN, "member": MEMBER, "guest": GUEST, "other_member": MEMBER}
    for name, role in roles.items():
        WorkspaceMember.objects.create(workspace=setup.workspace, member=setup.users[name], role=role)
    for project in (setup.project, setup.other_project):
        State.objects.create(project=project, name="Backlog", color="#000", group="backlog", default=True)
    slug, project = setup.workspace.slug, setup.project
    v1 = f"/api/v1/workspaces/{slug}/projects/{project.id}/"
    app = f"/api/workspaces/{slug}/projects/{project.id}/"
    return SimpleNamespace(
        **vars(setup),
        app_clients={name: session_client(user) for name, user in setup.users.items()},
        v1=lambda path="", project=None: (
            v1 if project is None else f"/api/v1/workspaces/{slug}/projects/{project.id}/"
        )
        + path,
        app=lambda path="": app + path,
        slug=slug,
    )


def add_type(project, name, **fields):
    issue_type = IssueType.objects.create(workspace=project.workspace, name=name, **fields)
    ProjectIssueType.objects.create(project=project, issue_type=issue_type, is_default=fields.get("is_default", False))
    return issue_type


def types_on(kinds, project=None):
    return enable_work_item_types((project or kinds.project).id)


def activity_runs():
    """Patches where the work item views queue issue_activity, running it for real."""
    return [
        mock.patch(target, **{"delay.side_effect": lambda **kwargs: run_issue_activity(**kwargs)})
        for target in ("plane.api.views.issue.issue_activity", "plane.app.views.issue.base.issue_activity")
    ]


class TestTurningTypesOn:
    def test_existing_work_items_get_the_default_type(self, kinds):
        first = make_work_item(kinds, kinds.users["admin"], name="First")
        archived = make_work_item(kinds, kinds.users["admin"], name="Old")
        Issue.all_objects.filter(pk=archived.pk).update(archived_at="2026-01-01")
        elsewhere = make_work_item(kinds, kinds.users["admin"], project=kinds.other_project)

        default = types_on(kinds)

        assert default.name == DEFAULT_TYPE_NAME
        assert default.is_default and default.is_active and not default.is_epic
        assert default.logo_props == DEFAULT_LOGO
        assert Project.objects.get(pk=kinds.project.pk).is_issue_type_enabled
        assert set(Issue.all_objects.filter(project=kinds.project).values_list("type_id", flat=True)) == {default.id}
        first.refresh_from_db()
        assert first.type_id == default.id
        elsewhere.refresh_from_db()
        assert elsewhere.type_id is None

    def test_turning_on_twice_makes_one_default_type(self, kinds):
        assert types_on(kinds) == types_on(kinds)
        assert ProjectIssueType.objects.filter(project=kinds.project).count() == 1

    def test_new_work_items_get_the_default_type(self, kinds):
        before = make_work_item(kinds, kinds.users["admin"])
        assert before.type_id is None
        default = types_on(kinds)
        assert make_work_item(kinds, kinds.users["admin"]).type_id == default.id

    def test_turning_on_through_a_project_update_sets_types_up(self, kinds):
        work_item = make_work_item(kinds, kinds.users["admin"])
        kinds.project.is_issue_type_enabled = True
        kinds.project.save()
        work_item.refresh_from_db()
        assert work_item.type is not None and work_item.type.is_default

    def test_types_stay_on(self, kinds):
        types_on(kinds)
        project = Project.objects.get(pk=kinds.project.pk)
        project.is_issue_type_enabled = False
        project.save()
        assert Project.objects.get(pk=kinds.project.pk).is_issue_type_enabled


class TestProjectFeatures:
    def test_shape(self, kinds):
        response = kinds.clients["guest"].get(kinds.v1("features/"))
        assert response.status_code == 200
        assert set(response.json()) == FEATURE_KEYS
        assert response.json()["work_item_types"] is False
        assert response.json()["epics"] is False

    def test_admin_turns_types_on(self, kinds):
        work_item = make_work_item(kinds, kinds.users["admin"])
        response = kinds.clients["admin"].patch(kinds.v1("features/"), {"work_item_types": True}, format="json")
        assert response.status_code == 200
        assert response.json()["work_item_types"] is True
        work_item.refresh_from_db()
        assert work_item.type.name == DEFAULT_TYPE_NAME

    def test_members_cant_change_features(self, kinds):
        for user in ("member", "guest"):
            response = kinds.clients[user].patch(kinds.v1("features/"), {"work_item_types": True}, format="json")
            assert response.status_code == 403
        assert not Project.objects.get(pk=kinds.project.pk).is_issue_type_enabled

    def test_types_cant_be_turned_off(self, kinds):
        types_on(kinds)
        response = kinds.clients["admin"].patch(kinds.v1("features/"), {"work_item_types": False}, format="json")
        assert response.status_code == 400
        assert Project.objects.get(pk=kinds.project.pk).is_issue_type_enabled

    def test_unavailable_features_are_refused(self, kinds):
        for name in ("epics", "workflows"):
            response = kinds.clients["admin"].patch(kinds.v1("features/"), {name: True}, format="json")
            assert response.status_code == 400
            assert name in response.json()

    def test_other_features_turn_on_and_off(self, kinds):
        response = kinds.clients["admin"].patch(
            kinds.v1("features/"), {"cycles": False, "intakes": True}, format="json"
        )
        assert response.status_code == 200
        project = Project.objects.get(pk=kinds.project.pk)
        assert project.cycle_view is False and project.intake_view is True
        assert project.project_intake.filter(is_default=True).exists()

    def test_workspace_features_say_types_are_per_project(self, kinds):
        response = kinds.clients["member"].get(f"/api/v1/workspaces/{kinds.slug}/features/")
        assert response.status_code == 200
        assert response.json()["work_item_types"] is False

    def test_workspace_type_routes_say_types_are_per_project(self, kinds):
        for method, path in (
            ("get", "work-item-types/"),
            ("post", "work-item-types/"),
            ("post", f"projects/{kinds.project.id}/import-work-item-types/"),
        ):
            response = getattr(kinds.clients["admin"], method)(f"/api/v1/workspaces/{kinds.slug}/{path}", {})
            assert response.status_code == 400
            assert response.json()["code"] == "workspace_not_managed"


class TestV1Types:
    def test_list_is_a_plain_array_in_the_documented_shape(self, kinds):
        default = types_on(kinds)
        response = kinds.clients["guest"].get(kinds.v1("work-item-types/"))
        assert response.status_code == 200
        [row] = response.json()
        assert set(row) == DOCUMENTED_FIELDS
        assert row["id"] == str(default.id)
        assert row["project_ids"] == [str(kinds.project.id)]
        assert row["level"] == 0
        assert row["is_default"] is True

    def test_list_is_empty_with_types_off(self, kinds):
        response = kinds.clients["member"].get(kinds.v1("work-item-types/"))
        assert response.status_code == 200
        assert response.json() == []

    def test_outsiders_cant_read(self, kinds):
        types_on(kinds, kinds.other_project)
        response = kinds.clients["member"].get(kinds.v1("work-item-types/", project=kinds.other_project))
        assert response.status_code == 403

    def test_admin_creates(self, kinds):
        types_on(kinds)
        response = kinds.clients["admin"].post(
            kinds.v1("work-item-types/"),
            {"name": "  Bug ", "description": "Something broken", "external_source": "jira", "external_id": "B"},
            format="json",
        )
        assert response.status_code == 201, response.json()
        body = response.json()
        assert set(body) == DOCUMENTED_FIELDS
        assert body["name"] == "Bug"
        assert body["is_default"] is False and body["is_active"] is True and body["is_epic"] is False
        assert body["logo_props"] == DEFAULT_LOGO
        assert body["external_id"] == "B"
        assert body["project_ids"] == [str(kinds.project.id)]

    def test_members_and_guests_cant_create(self, kinds):
        types_on(kinds)
        for user in ("member", "guest"):
            response = kinds.clients[user].post(kinds.v1("work-item-types/"), {"name": "Bug"}, format="json")
            assert response.status_code == 403

    def test_create_needs_types_on(self, kinds):
        response = kinds.clients["admin"].post(kinds.v1("work-item-types/"), {"name": "Bug"}, format="json")
        assert response.status_code == 400
        assert "off" in response.json()["error"]

    def test_names_are_unique_in_the_project_ignoring_case(self, kinds):
        types_on(kinds)
        bug = add_type(kinds.project, "Bug")
        response = kinds.clients["admin"].post(kinds.v1("work-item-types/"), {"name": "bug"}, format="json")
        assert response.status_code == 409
        assert response.json()["id"] == str(bug.id)
        # Another project may use the name.
        types_on(kinds, kinds.other_project)
        response = kinds.clients["admin"].post(
            kinds.v1("work-item-types/", project=kinds.other_project), {"name": "Bug"}, format="json"
        )
        assert response.status_code == 201

    def test_renaming_to_a_taken_name_is_a_conflict_as_on_create(self, kinds):
        types_on(kinds)
        bug = add_type(kinds.project, "Bug")
        task = add_type(kinds.project, "Task")
        response = kinds.clients["admin"].patch(kinds.v1(f"work-item-types/{task.id}/"), {"name": "bug"}, format="json")
        assert response.status_code == 409
        assert response.json()["id"] == str(bug.id)
        # A type may keep its own name, in another case too.
        response = kinds.clients["admin"].patch(kinds.v1(f"work-item-types/{bug.id}/"), {"name": "BUG"}, format="json")
        assert response.status_code == 200
        assert response.json()["name"] == "BUG"

    def test_is_default_false_is_fine_except_on_the_default(self, kinds):
        default = types_on(kinds)
        response = kinds.clients["admin"].post(
            kinds.v1("work-item-types/"), {"name": "Bug", "is_default": False}, format="json"
        )
        assert response.status_code == 201, response.json()
        assert response.json()["is_default"] is False
        bug_id = response.json()["id"]
        response = kinds.clients["admin"].patch(
            kinds.v1(f"work-item-types/{bug_id}/"), {"is_default": False}, format="json"
        )
        assert response.status_code == 200
        response = kinds.clients["admin"].patch(
            kinds.v1(f"work-item-types/{default.id}/"), {"is_default": False}, format="json"
        )
        assert response.status_code == 400
        assert "is_default" in response.json()

    def test_epic_types_cant_be_made(self, kinds):
        types_on(kinds)
        response = kinds.clients["admin"].post(
            kinds.v1("work-item-types/"), {"name": "Epic", "is_epic": True}, format="json"
        )
        assert response.status_code == 400

    def test_retrieve_only_the_projects_types(self, kinds):
        types_on(kinds)
        other = types_on(kinds, kinds.other_project)
        assert kinds.clients["admin"].get(kinds.v1(f"work-item-types/{other.id}/")).status_code == 404
        default = IssueType.objects.get(project_issue_types__project=kinds.project)
        response = kinds.clients["guest"].get(kinds.v1(f"work-item-types/{default.id}/"))
        assert response.status_code == 200
        assert response.json()["name"] == DEFAULT_TYPE_NAME

    def test_update(self, kinds):
        types_on(kinds)
        bug = add_type(kinds.project, "Bug")
        response = kinds.clients["admin"].patch(
            kinds.v1(f"work-item-types/{bug.id}/"),
            {"name": "Defect", "is_active": False, "logo_props": {"in_use": "emoji", "emoji": {"value": "128027"}}},
            format="json",
        )
        assert response.status_code == 200, response.json()
        bug.refresh_from_db()
        assert (bug.name, bug.is_active, bug.logo_props["in_use"]) == ("Defect", False, "emoji")

    def test_bad_logo_is_refused(self, kinds):
        types_on(kinds)
        bug = add_type(kinds.project, "Bug")
        response = kinds.clients["admin"].patch(
            kinds.v1(f"work-item-types/{bug.id}/"), {"logo_props": {"in_use": "picture"}}, format="json"
        )
        assert response.status_code == 400

    def test_member_cant_update(self, kinds):
        default = types_on(kinds)
        response = kinds.clients["member"].patch(
            kinds.v1(f"work-item-types/{default.id}/"), {"name": "X"}, format="json"
        )
        assert response.status_code == 403

    def test_default_stays_active(self, kinds):
        default = types_on(kinds)
        response = kinds.clients["admin"].patch(
            kinds.v1(f"work-item-types/{default.id}/"), {"is_active": False}, format="json"
        )
        assert response.status_code == 400
        assert "is_active" in response.json()

    def test_making_another_type_the_default(self, kinds):
        default = types_on(kinds)
        bug = add_type(kinds.project, "Bug")
        response = kinds.clients["admin"].patch(
            kinds.v1(f"work-item-types/{bug.id}/"), {"is_default": True}, format="json"
        )
        assert response.status_code == 200
        assert response.json()["is_default"] is True
        default.refresh_from_db()
        assert default.is_default is False
        assert ProjectIssueType.objects.get(project=kinds.project, is_default=True).issue_type_id == bug.id
        # New work items now get it.
        assert make_work_item(kinds, kinds.users["admin"]).type_id == bug.id

    def test_inactive_type_cant_become_the_default(self, kinds):
        types_on(kinds)
        bug = add_type(kinds.project, "Bug", is_active=False)
        response = kinds.clients["admin"].patch(
            kinds.v1(f"work-item-types/{bug.id}/"), {"is_default": True}, format="json"
        )
        assert response.status_code == 400

    def test_delete_unused_type(self, kinds):
        types_on(kinds)
        bug = add_type(kinds.project, "Bug")
        response = kinds.clients["admin"].delete(kinds.v1(f"work-item-types/{bug.id}/"))
        assert response.status_code == 204
        assert not IssueType.objects.filter(pk=bug.pk).exists()
        assert [row["name"] for row in kinds.clients["admin"].get(kinds.v1("work-item-types/")).json()] == [
            DEFAULT_TYPE_NAME
        ]

    def test_type_in_use_cant_be_deleted(self, kinds):
        types_on(kinds)
        bug = add_type(kinds.project, "Bug")
        work_item = make_work_item(kinds, kinds.users["admin"], type=bug)
        Issue.objects.filter(pk=work_item.pk).update(archived_at="2026-01-01")
        response = kinds.clients["admin"].delete(kinds.v1(f"work-item-types/{bug.id}/"))
        assert response.status_code == 400
        assert response.json()["work_item_count"] == 1
        assert IssueType.objects.filter(pk=bug.pk).exists()

    def test_default_cant_be_deleted(self, kinds):
        default = types_on(kinds)
        response = kinds.clients["admin"].delete(kinds.v1(f"work-item-types/{default.id}/"))
        assert response.status_code == 400

    def test_member_cant_delete(self, kinds):
        types_on(kinds)
        bug = add_type(kinds.project, "Bug")
        assert kinds.clients["member"].delete(kinds.v1(f"work-item-types/{bug.id}/")).status_code == 403


class TestV1WorkItems:
    def create(self, kinds, client="member", **body):
        return kinds.clients[client].post(kinds.v1("work-items/"), {"name": "Task", **body}, format="json")

    def test_create_with_a_type(self, kinds):
        types_on(kinds)
        bug = add_type(kinds.project, "Bug")
        response = self.create(kinds, type_id=str(bug.id))
        assert response.status_code == 201, response.json()
        assert response.json()["type_id"] == str(bug.id)
        assert Issue.objects.get(pk=response.json()["id"]).type_id == bug.id

    def test_create_without_a_type_gets_the_default(self, kinds):
        default = types_on(kinds)
        response = self.create(kinds)
        assert response.status_code == 201
        assert response.json()["type_id"] == str(default.id)

    def test_type_of_another_project_is_refused(self, kinds):
        types_on(kinds)
        other = types_on(kinds, kinds.other_project)
        response = self.create(kinds, type_id=str(other.id))
        assert response.status_code == 400
        assert "type_id" in response.json()

    def test_inactive_type_is_refused(self, kinds):
        types_on(kinds)
        old = add_type(kinds.project, "Old", is_active=False)
        assert self.create(kinds, type_id=str(old.id)).status_code == 400

    def test_type_is_refused_with_types_off(self, kinds):
        other = types_on(kinds, kinds.other_project)
        response = self.create(kinds, type_id=str(other.id))
        assert response.status_code == 400
        assert self.create(kinds).json()["type_id"] is None

    def test_changing_the_type_is_in_the_activity(self, kinds):
        default = types_on(kinds)
        bug = add_type(kinds.project, "Bug")
        work_item = make_work_item(kinds, kinds.users["admin"])
        with activity_runs()[0], mock.patch("plane.bgtasks.issue_activities_task.notifications"):
            response = kinds.clients["member"].patch(
                kinds.v1(f"work-items/{work_item.id}/"), {"type_id": str(bug.id)}, format="json"
            )
        assert response.status_code == 200, response.json()
        work_item.refresh_from_db()
        assert work_item.type_id == bug.id
        activity = IssueActivity.objects.get(issue=work_item, field="type")
        assert (activity.old_value, activity.new_value) == (default.name, "Bug")
        assert (activity.old_identifier, activity.new_identifier) == (default.id, bug.id)

    def test_type_cant_be_cleared(self, kinds):
        types_on(kinds)
        work_item = make_work_item(kinds, kinds.users["admin"])
        response = kinds.clients["member"].patch(
            kinds.v1(f"work-items/{work_item.id}/"), {"type_id": None}, format="json"
        )
        assert response.status_code == 400

    def test_a_deactivated_type_stays_on_its_work_items(self, kinds):
        types_on(kinds)
        old = add_type(kinds.project, "Old")
        work_item = make_work_item(kinds, kinds.users["admin"], type=old)
        IssueType.objects.filter(pk=old.pk).update(is_active=False)
        response = kinds.clients["member"].patch(
            kinds.v1(f"work-items/{work_item.id}/"), {"name": "Renamed", "type_id": str(old.id)}, format="json"
        )
        assert response.status_code == 200
        work_item.refresh_from_db()
        assert work_item.type_id == old.id

    def test_pql_finds_work_items_by_type(self, kinds):
        types_on(kinds)
        bug = add_type(kinds.project, "Bug")
        make_work_item(kinds, kinds.users["admin"], name="Crash", type=bug)
        make_work_item(kinds, kinds.users["admin"], name="Feature")
        response = kinds.clients["member"].get(kinds.v1("work-items/"), {"pql": f'type = "{bug.id}"'})
        assert response.status_code == 200
        assert [row["name"] for row in response.json()["results"]] == ["Crash"]


class TestAppEndpoints:
    def test_admin_turns_types_on(self, kinds):
        response = kinds.app_clients["admin"].post(kinds.app("work-item-types/enable/"))
        assert response.status_code == 200
        [default] = response.json()
        assert default["name"] == DEFAULT_TYPE_NAME and default["is_default"]

    def test_members_cant_turn_types_on(self, kinds):
        for user in ("member", "guest"):
            assert kinds.app_clients[user].post(kinds.app("work-item-types/enable/")).status_code == 403

    def test_crud_with_the_session(self, kinds):
        types_on(kinds)
        client = kinds.app_clients["admin"]
        created = client.post(kinds.app("work-item-types/"), {"name": "Bug"}, format="json")
        assert created.status_code == 201
        type_id = created.json()["id"]
        updated = client.patch(kinds.app(f"work-item-types/{type_id}/"), {"description": "x"}, format="json")
        assert updated.json()["description"] == "x"
        assert len(kinds.app_clients["guest"].get(kinds.app("work-item-types/")).json()) == 2
        assert client.delete(kinds.app(f"work-item-types/{type_id}/")).status_code == 204
        assert kinds.app_clients["member"].post(kinds.app("work-item-types/"), {"name": "B"}).status_code == 403

    def test_workspace_list_has_the_types_of_the_users_projects(self, kinds):
        mine = types_on(kinds)
        others = types_on(kinds, kinds.other_project)
        response = kinds.app_clients["member"].get(f"/api/workspaces/{kinds.slug}/work-item-types/")
        assert response.status_code == 200
        assert [row["id"] for row in response.json()] == [str(mine.id)]
        response = kinds.app_clients["admin"].get(f"/api/workspaces/{kinds.slug}/work-item-types/")
        assert {row["id"] for row in response.json()} == {str(mine.id), str(others.id)}

    def test_workspace_list_queries_dont_grow_with_types(self, kinds):
        types_on(kinds)
        types_on(kinds, kinds.other_project)
        url = f"/api/workspaces/{kinds.slug}/work-item-types/"
        client = kinds.app_clients["admin"]
        client.get(url)  # warm up the session and permission lookups
        with CaptureQueriesContext(connection) as before:
            assert len(client.get(url).json()) == 2
        for index in range(4):
            add_type(kinds.project, f"Type {index}")
            add_type(kinds.other_project, f"Type {index}")
        with CaptureQueriesContext(connection) as after:
            response = client.get(url)
        assert len(response.json()) == 10
        assert len(after.captured_queries) == len(before.captured_queries)
        # project_ids still comes back for each type.
        assert all(len(row["project_ids"]) == 1 for row in response.json())

    def test_project_list_says_whether_types_are_on(self, kinds):
        types_on(kinds)
        response = kinds.app_clients["member"].get(f"/api/workspaces/{kinds.slug}/projects/")
        assert response.status_code == 200
        [project] = [row for row in response.json() if row["id"] == str(kinds.project.id)]
        assert project["is_issue_type_enabled"] is True


class TestAppWorkItems:
    def test_create_with_a_type(self, kinds):
        types_on(kinds)
        bug = add_type(kinds.project, "Bug")
        response = kinds.app_clients["member"].post(
            kinds.app("issues/"), {"name": "Crash", "type_id": str(bug.id)}, format="json"
        )
        assert response.status_code == 201, response.json()
        assert response.json()["type_id"] == str(bug.id)

    def test_create_without_a_type_gets_the_default(self, kinds):
        default = types_on(kinds)
        response = kinds.app_clients["member"].post(kinds.app("issues/"), {"name": "Task"}, format="json")
        assert response.status_code == 201
        assert response.json()["type_id"] == str(default.id)

    def test_change_type_records_activity(self, kinds):
        default = types_on(kinds)
        bug = add_type(kinds.project, "Bug")
        work_item = make_work_item(kinds, kinds.users["admin"])
        with (
            activity_runs()[1],
            mock.patch("plane.bgtasks.issue_activities_task.notifications"),
            mock.patch("plane.bgtasks.issue_activities_task.redis_instance"),
        ):
            response = kinds.app_clients["member"].patch(
                kinds.app(f"issues/{work_item.id}/"), {"type_id": str(bug.id)}, format="json"
            )
        assert response.status_code == 204
        work_item.refresh_from_db()
        assert work_item.type_id == bug.id
        activity = IssueActivity.objects.get(issue=work_item, field="type")
        assert (activity.old_value, activity.new_value, activity.verb) == (default.name, "Bug", "updated")

    def test_inactive_type_is_refused(self, kinds):
        types_on(kinds)
        old = add_type(kinds.project, "Old", is_active=False)
        work_item = make_work_item(kinds, kinds.users["admin"])
        response = kinds.app_clients["member"].patch(
            kinds.app(f"issues/{work_item.id}/"), {"type_id": str(old.id)}, format="json"
        )
        assert response.status_code == 400

    def test_the_type_field_itself_is_read_only(self, kinds):
        types_on(kinds)
        other = types_on(kinds, kinds.other_project)
        work_item = make_work_item(kinds, kinds.users["admin"])
        kinds.app_clients["member"].patch(kinds.app(f"issues/{work_item.id}/"), {"type": str(other.id)}, format="json")
        work_item.refresh_from_db()
        assert work_item.type_id != other.id

    def test_list_filter_and_group_by_type(self, kinds):
        default = types_on(kinds)
        bug = add_type(kinds.project, "Bug")
        make_work_item(kinds, kinds.users["admin"], name="Crash", type=bug)
        make_work_item(kinds, kinds.users["admin"], name="Task")
        client = kinds.app_clients["member"]

        response = client.get(kinds.app("issues/"))
        assert response.status_code == 200
        assert {row["name"]: row["type_id"] for row in response.json()["results"]} == {
            "Crash": str(bug.id),
            "Task": str(default.id),
        }

        filters = json.dumps({"type_id__in": str(bug.id)})
        response = client.get(kinds.app("issues/"), {"filters": filters})
        assert response.status_code == 200, response.json()
        assert [row["name"] for row in response.json()["results"]] == ["Crash"]

        # Loading more of one group filters by the group's value, here the legacy issue_type param.
        response = client.get(kinds.app("issues/"), {"issue_type": str(default.id)})
        assert [row["name"] for row in response.json()["results"]] == ["Task"]

        response = client.get(kinds.app("issues/"), {"group_by": "type_id"})
        assert response.status_code == 200, response.json()
        groups = response.json()["results"]
        assert {key for key, group in groups.items() if group["total_results"]} == {str(bug.id), str(default.id)}
        assert [row["name"] for row in groups[str(bug.id)]["results"]] == ["Crash"]


class TestBulkTypeChange:
    @pytest.fixture
    def send(self, kinds, django_capture_on_commit_callbacks):
        def send(properties, items, user="member"):
            with django_capture_on_commit_callbacks(execute=True):
                return kinds.app_clients[user].post(
                    kinds.app("bulk-operation-issues/"),
                    {"issue_ids": [str(item.id) for item in items], "properties": properties},
                    format="json",
                )

        return send

    def test_changes_the_type_of_every_work_item(self, kinds, send):
        types_on(kinds)
        bug = add_type(kinds.project, "Bug")
        items = [make_work_item(kinds, kinds.users["admin"]) for _ in range(2)]
        with (
            mock.patch(
                "plane.typeb.app.bulk_operations.issue_activity",
                **{"delay.side_effect": lambda **kwargs: run_issue_activity(**kwargs)},
            ),
            mock.patch("plane.bgtasks.issue_activities_task.notifications"),
            mock.patch("plane.bgtasks.issue_activities_task.redis_instance"),
        ):
            response = send({"type_id": str(bug.id)}, items)
        assert response.status_code == 204
        assert set(Issue.objects.filter(pk__in=[item.pk for item in items]).values_list("type_id", flat=True)) == {
            bug.id
        }
        assert IssueActivity.objects.filter(issue__in=items, field="type", new_value="Bug").count() == 2

    def test_refuses_an_inactive_type(self, kinds, send):
        types_on(kinds)
        old = add_type(kinds.project, "Old", is_active=False)
        response = send({"type_id": str(old.id)}, [make_work_item(kinds, kinds.users["admin"])])
        assert response.status_code == 400

    def test_refuses_clearing_the_type(self, kinds, send):
        types_on(kinds)
        response = send({"type_id": None}, [make_work_item(kinds, kinds.users["admin"])])
        assert response.status_code == 400

    def test_refuses_types_with_types_off(self, kinds, send):
        other = types_on(kinds, kinds.other_project)
        response = send({"type_id": str(other.id)}, [make_work_item(kinds, kinds.users["admin"])])
        assert response.status_code == 400
