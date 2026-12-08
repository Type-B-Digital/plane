# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Work item templates: the v1 API at the SDK's paths (project and workspace), the web app's endpoints, who may do
what, template_data's checks, and reading templates whose references are gone."""

from unittest import mock

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from plane.db.models import (
    Estimate,
    EstimatePoint,
    IssueType,
    Label,
    Module,
    Project,
    ProjectMember,
    State,
    WorkspaceMember,
)
from plane.db.models.issue_type import ProjectIssueType
from plane.tests.factories import ProjectFactory, UserFactory
from plane.typeb.models import WorkItemTemplate
from plane.typeb.tests.helpers import ADMIN, GUEST, MEMBER, client_for
from plane.typeb.work_item_templates import (
    GUESTS_CANNOT_USE,
    NAME_TAKEN,
    NO_PROPERTIES,
    ONLY_ADMINS_MANAGE,
    PROJECT_REQUIRED,
)


@pytest.fixture(autouse=True)
def no_celery():
    # Soft deletes queue a task that soft-deletes related rows.
    with mock.patch("celery.app.task.Task.delay"):
        yield


@pytest.fixture
def tpl(setup):
    """The setup project with something of each kind a template can name, everyone in the workspace, and URLs."""
    roles = {"admin": ADMIN, "member": MEMBER, "guest": GUEST, "other_member": MEMBER}
    for name, user in setup.users.items():
        WorkspaceMember.objects.create(workspace=setup.workspace, member=user, role=roles[name])
    project = setup.project
    setup.state = State.objects.create(project=project, name="Todo", color="#ccc", group="unstarted")
    setup.other_state = State.objects.create(project=project, name="Doing", color="#0af", group="started")
    setup.label = Label.objects.create(workspace=setup.workspace, project=project, name="bug", color="#f00")
    setup.module = Module.objects.create(project=project, name="Billing")
    estimate = Estimate.objects.create(project=project, name="Time", type="time")
    setup.point = EstimatePoint.objects.create(project=project, estimate=estimate, key=0, value="90")
    Project.objects.filter(pk=project.pk).update(estimate=estimate)
    slug = setup.workspace.slug
    setup.v1 = f"/api/v1/workspaces/{slug}/projects/{project.id}/workitems/templates/"
    setup.v1_workspace = f"/api/v1/workspaces/{slug}/workitems/templates/"
    setup.app = f"/api/workspaces/{slug}/projects/{project.id}/work-item-templates/"
    setup.sessions = {}
    for name, user in setup.users.items():
        client = APIClient()
        client.force_authenticate(user=user)
        setup.sessions[name] = client
    return setup


def make_template(setup, project=None, name="Bug report", **template_data):
    return WorkItemTemplate.objects.create(
        project=project or setup.project, name=name, template_data={"name": "", **template_data}
    )


def full_data(setup):
    return {
        "name": "Bug: ",
        "description_html": "<p>Steps to reproduce</p>",
        "priority": "high",
        "state": {"id": str(setup.state.id)},
        "labels": [str(setup.label.id)],
        "assignees": [{"id": str(setup.users["member"].id)}],
        "modules": [str(setup.module.id)],
        "estimate_point": str(setup.point.id),
    }


@pytest.mark.unit
@pytest.mark.django_db
class TestManaging:
    def test_admins_create_a_template_in_plane_shape(self, tpl):
        response = tpl.clients["admin"].post(
            tpl.v1,
            {"name": "Bug report", "short_description": "For bugs", "template_data": full_data(tpl)},
            format="json",
        )

        assert response.status_code == 201
        body = response.json()
        assert body["name"] == "Bug report"
        assert body["short_description"] == "For bugs"
        assert body["template_type"] == "workitem"
        assert body["project"] == str(tpl.project.id)
        assert body["workspace"] == str(tpl.workspace.id)
        data = body["template_data"]
        assert (data["name"], data["description_html"], data["priority"]) == (
            "Bug: ",
            "<p>Steps to reproduce</p>",
            "high",
        )
        assert data["state"] == {"id": str(tpl.state.id), "name": "Todo", "group": "unstarted", "color": "#ccc"}
        assert data["labels"] == [{"id": str(tpl.label.id), "name": "bug", "color": "#f00"}]
        assert data["assignees"] == [
            {"id": str(tpl.users["member"].id), "display_name": tpl.users["member"].display_name}
        ]
        assert data["modules"] == [{"id": str(tpl.module.id), "name": "Billing"}]
        assert data["estimate_point"] == {"id": str(tpl.point.id), "value": "90"}
        assert (data["type"], data["properties"]) == ({}, [])
        # Stored as references by id only, so renaming a label doesn't make the template stale.
        stored = WorkItemTemplate.objects.get(pk=body["id"]).template_data
        assert stored["labels"] == [{"id": str(tpl.label.id)}]
        assert stored["state"] == {"id": str(tpl.state.id)}

    def test_a_template_needs_only_a_name(self, tpl):
        response = tpl.clients["admin"].post(tpl.v1, {"name": "Blank"}, format="json")

        assert response.status_code == 201
        assert response.json()["template_data"] == {
            "name": "",
            "description_html": "",
            "priority": "none",
            "state": {},
            "type": {},
            "estimate_point": {},
            "assignees": [],
            "labels": [],
            "modules": [],
            "properties": [],
        }
        assert response.json()["short_description"] == ""

    def test_takes_the_work_item_field_names_too(self, tpl):
        response = tpl.clients["admin"].post(
            tpl.v1,
            {
                "name": "Aliases",
                "template_data": {
                    "state_id": str(tpl.state.id),
                    "label_ids": [str(tpl.label.id), str(tpl.label.id)],
                    "assignee_ids": [str(tpl.users["admin"].id)],
                    "module_ids": [],
                    "estimate_point_id": None,
                },
            },
            format="json",
        )

        assert response.status_code == 201
        data = response.json()["template_data"]
        assert data["state"]["id"] == str(tpl.state.id)
        assert [label["id"] for label in data["labels"]] == [str(tpl.label.id)]
        assert [person["id"] for person in data["assignees"]] == [str(tpl.users["admin"].id)]

    def test_an_update_merges_template_data(self, tpl):
        template = make_template(tpl, priority="low", labels=[{"id": str(tpl.label.id)}])

        response = tpl.clients["admin"].patch(
            f"{tpl.v1}{template.id}/", {"template_data": {"priority": "urgent"}}, format="json"
        )

        assert response.status_code == 200
        data = response.json()["template_data"]
        assert data["priority"] == "urgent"
        assert [label["id"] for label in data["labels"]] == [str(tpl.label.id)]
        assert response.json()["name"] == "Bug report"

    def test_the_sdks_update_path_without_a_trailing_slash_works(self, tpl):
        template = make_template(tpl)

        response = tpl.clients["admin"].patch(f"{tpl.v1}{template.id}", {"name": "Renamed"}, format="json")

        assert response.status_code == 200
        assert WorkItemTemplate.objects.get(pk=template.id).name == "Renamed"

    def test_clearing_references(self, tpl):
        template = make_template(tpl, state={"id": str(tpl.state.id)}, labels=[{"id": str(tpl.label.id)}])

        response = tpl.clients["admin"].patch(
            f"{tpl.v1}{template.id}/", {"template_data": {"state": None, "labels": []}}, format="json"
        )

        assert (response.json()["template_data"]["state"], response.json()["template_data"]["labels"]) == ({}, [])

    def test_deleting_is_soft(self, tpl):
        template = make_template(tpl)

        response = tpl.clients["admin"].delete(f"{tpl.v1}{template.id}/")

        assert response.status_code == 204
        assert not WorkItemTemplate.objects.filter(pk=template.id).exists()
        assert WorkItemTemplate.all_objects.get(pk=template.id).deleted_at is not None
        assert tpl.clients["admin"].get(tpl.v1).json() == []

    def test_lists_a_projects_templates_by_name_as_a_plain_array(self, tpl):
        make_template(tpl, name="Story")
        make_template(tpl, name="Bug")
        make_template(tpl, project=tpl.other_project, name="Elsewhere")

        response = tpl.clients["member"].get(tpl.v1)

        assert response.status_code == 200
        assert [row["name"] for row in response.json()] == ["Bug", "Story"]

    def test_gets_one(self, tpl):
        template = make_template(tpl)

        response = tpl.clients["member"].get(f"{tpl.v1}{template.id}/")

        assert response.status_code == 200
        assert response.json()["id"] == str(template.id)

    def test_a_template_in_another_project_is_not_found(self, tpl):
        template = make_template(tpl, project=tpl.other_project)

        assert tpl.clients["admin"].get(f"{tpl.v1}{template.id}/").status_code == 404
        assert tpl.clients["admin"].patch(f"{tpl.v1}{template.id}/", {"name": "x"}, format="json").status_code == 404

    def test_an_archived_project_is_not_found(self, tpl):
        Project.objects.filter(pk=tpl.project.pk).update(archived_at=timezone.now())

        assert tpl.clients["admin"].get(tpl.v1).status_code == 404


@pytest.mark.unit
@pytest.mark.django_db
class TestWhoMayDoWhat:
    @pytest.mark.parametrize("role", ["member", "other_member", "guest"])
    def test_only_project_admins_create_change_and_delete(self, tpl, role):
        template = make_template(tpl)
        client = tpl.clients[role]

        created = client.post(tpl.v1, {"name": "Mine"}, format="json")
        changed = client.patch(f"{tpl.v1}{template.id}/", {"name": "Mine"}, format="json")
        deleted = client.delete(f"{tpl.v1}{template.id}/")

        assert (created.status_code, changed.status_code, deleted.status_code) == (403, 403, 403)
        assert created.json()["error"] == ONLY_ADMINS_MANAGE
        assert WorkItemTemplate.objects.get(pk=template.id).name == "Bug report"

    def test_guests_cannot_see_templates(self, tpl):
        template = make_template(tpl)

        listed = tpl.clients["guest"].get(tpl.v1)
        got = tpl.clients["guest"].get(f"{tpl.v1}{template.id}/")

        assert (listed.status_code, got.status_code) == (403, 403)
        assert listed.json()["error"] == GUESTS_CANNOT_USE

    def test_people_outside_the_project_are_refused(self, tpl):
        outsider = UserFactory()
        WorkspaceMember.objects.create(workspace=tpl.workspace, member=outsider, role=MEMBER)

        assert client_for(outsider).get(tpl.v1).status_code == 403

    def test_a_workspace_admin_in_the_project_manages_templates(self, tpl):
        workspace_admin = UserFactory()
        WorkspaceMember.objects.create(workspace=tpl.workspace, member=workspace_admin, role=ADMIN)
        ProjectMember.objects.create(project=tpl.project, workspace=tpl.workspace, member=workspace_admin, role=GUEST)

        response = client_for(workspace_admin).post(tpl.v1, {"name": "From the workspace admin"}, format="json")

        assert response.status_code == 201

    def test_a_workspace_admin_outside_the_project_is_refused(self, tpl):
        workspace_admin = UserFactory()
        WorkspaceMember.objects.create(workspace=tpl.workspace, member=workspace_admin, role=ADMIN)

        assert client_for(workspace_admin).post(tpl.v1, {"name": "x"}, format="json").status_code == 403

    def test_an_admin_who_left_the_project_is_refused(self, tpl):
        ProjectMember.objects.filter(project=tpl.project, member=tpl.users["admin"]).update(is_active=False)
        WorkspaceMember.objects.filter(member=tpl.users["admin"]).update(role=MEMBER)

        assert tpl.clients["admin"].post(tpl.v1, {"name": "x"}, format="json").status_code == 403


@pytest.mark.unit
@pytest.mark.django_db
class TestValidation:
    @pytest.mark.parametrize(
        "template_data",
        [
            "not an object",
            {"colour": "red"},
            {"priority": "critical"},
            {"name": "x" * 256},
            {"state": "not-an-id"},
            {"labels": "one label"},
            {"state": ["a", "b"]},
            {"state": {"id": "8b9e3f0e-0000-4000-8000-000000000000"}},
            {"state_id": "8b9e3f0e-0000-4000-8000-000000000000", "state": None},
        ],
    )
    def test_refuses_invalid_template_data(self, tpl, template_data):
        response = tpl.clients["admin"].post(tpl.v1, {"name": "x", "template_data": template_data}, format="json")

        assert response.status_code == 400
        assert "template_data" in response.json()

    def test_refuses_references_from_another_project(self, tpl):
        other_label = Label.objects.create(workspace=tpl.workspace, project=tpl.other_project, name="other")

        response = tpl.clients["admin"].post(
            tpl.v1, {"name": "x", "template_data": {"labels": [str(other_label.id)]}}, format="json"
        )

        assert response.status_code == 400
        assert str(other_label.id) in response.json()["template_data"][0]

    def test_guests_and_outsiders_cannot_be_assignees(self, tpl):
        for person in (tpl.users["guest"], UserFactory()):
            response = tpl.clients["admin"].post(
                tpl.v1, {"name": "x", "template_data": {"assignees": [str(person.id)]}}, format="json"
            )
            assert response.status_code == 400

    def test_refuses_triage_states(self, tpl):
        triage = State.triage_objects.create(project=tpl.project, name="Triage", color="#fff", group="triage")

        response = tpl.clients["admin"].post(
            tpl.v1, {"name": "x", "template_data": {"state": str(triage.id)}}, format="json"
        )

        assert response.status_code == 400

    def test_refuses_custom_properties(self, tpl):
        response = tpl.clients["admin"].post(
            tpl.v1, {"name": "x", "template_data": {"properties": [{"id": "p", "value": 1}]}}, format="json"
        )

        assert response.json() == {"template_data": [NO_PROPERTIES]}

    @pytest.mark.parametrize("is_epic, types_on", [(True, True), (False, False)])
    def test_refuses_an_epic_type_and_a_type_while_types_are_off(self, tpl, is_epic, types_on):
        work_item_type = IssueType.objects.create(workspace=tpl.workspace, name="Epic", is_epic=is_epic)
        ProjectIssueType.objects.create(project=tpl.project, issue_type=work_item_type)
        Project.objects.filter(pk=tpl.project.pk).update(is_issue_type_enabled=types_on)

        response = tpl.clients["admin"].post(
            tpl.v1, {"name": "x", "template_data": {"type": {"id": str(work_item_type.id)}}}, format="json"
        )

        assert response.status_code == 400

    def test_refuses_a_type_while_the_project_has_none(self, tpl):
        work_item_type = IssueType.objects.create(workspace=tpl.workspace, name="Bug")

        response = tpl.clients["admin"].post(
            tpl.v1, {"name": "x", "template_data": {"type": {"id": str(work_item_type.id)}}}, format="json"
        )

        assert response.status_code == 400

    @pytest.mark.parametrize("name", ["", "   "])
    def test_a_template_needs_a_name(self, tpl, name):
        assert tpl.clients["admin"].post(tpl.v1, {"name": name}, format="json").status_code == 400
        assert tpl.clients["admin"].post(tpl.v1, {"template_data": {}}, format="json").status_code == 400

    def test_names_are_unique_in_a_project(self, tpl):
        make_template(tpl, name="Bug report")
        make_template(tpl, project=tpl.other_project, name="Story")

        taken = tpl.clients["admin"].post(tpl.v1, {"name": "bug REPORT"}, format="json")
        elsewhere = tpl.clients["admin"].post(tpl.v1, {"name": "Story"}, format="json")

        assert taken.json() == {"name": [NAME_TAKEN]}
        assert elsewhere.status_code == 201

    def test_a_template_keeps_its_own_name_on_update(self, tpl):
        template = make_template(tpl, name="Bug report")

        response = tpl.clients["admin"].patch(f"{tpl.v1}{template.id}/", {"name": "Bug report"}, format="json")

        assert response.status_code == 200

    def test_cleans_the_description(self, tpl):
        response = tpl.clients["admin"].post(
            tpl.v1,
            {"name": "x", "template_data": {"description_html": "<p>Hi<script>alert(1)</script></p>"}},
            format="json",
        )

        assert response.status_code == 201
        assert "script" not in response.json()["template_data"]["description_html"]


@pytest.mark.unit
@pytest.mark.django_db
class TestMissingReferences:
    def test_reading_skips_what_no_longer_exists(self, tpl):
        response = tpl.clients["admin"].post(
            tpl.v1, {"name": "Bug report", "template_data": full_data(tpl)}, format="json"
        )
        template_id = response.json()["id"]

        tpl.label.delete()
        tpl.state.delete()
        ProjectMember.objects.filter(project=tpl.project, member=tpl.users["member"]).update(is_active=False)
        Module.objects.filter(pk=tpl.module.pk).update(archived_at=timezone.now())
        Project.objects.filter(pk=tpl.project.pk).update(estimate=None)

        for read in (
            tpl.clients["admin"].get(f"{tpl.v1}{template_id}/").json(),
            tpl.clients["admin"].get(tpl.v1).json()[0],
            tpl.clients["admin"].get(tpl.v1_workspace).json()[0],
        ):
            data = read["template_data"]
            assert (data["state"], data["labels"], data["assignees"], data["modules"], data["estimate_point"]) == (
                {},
                [],
                [],
                [],
                {},
            )
            assert (data["name"], data["priority"]) == ("Bug: ", "high")

    def test_keeps_what_still_exists_next_to_what_doesnt(self, tpl):
        second = Label.objects.create(workspace=tpl.workspace, project=tpl.project, name="ui")
        template = make_template(tpl, labels=[{"id": str(tpl.label.id)}, {"id": str(second.id)}])
        tpl.label.delete()

        labels = tpl.clients["member"].get(f"{tpl.v1}{template.id}/").json()["template_data"]["labels"]

        assert labels == [{"id": str(second.id), "name": "ui", "color": ""}]

    def test_updating_other_fields_works_with_stale_references(self, tpl):
        template = make_template(tpl, labels=[{"id": str(tpl.label.id)}])
        tpl.label.delete()

        response = tpl.clients["admin"].patch(
            f"{tpl.v1}{template.id}/", {"template_data": {"priority": "low"}}, format="json"
        )

        assert response.status_code == 200
        assert response.json()["template_data"]["labels"] == []

    def test_tolerates_malformed_stored_data(self, tpl):
        template = make_template(tpl, priority="critical", state="nonsense", labels="bug", assignees=[None, 5])

        data = tpl.clients["admin"].get(f"{tpl.v1}{template.id}/").json()["template_data"]

        assert (data["priority"], data["state"], data["labels"], data["assignees"]) == ("none", {}, [], [])

    def test_a_type_counts_while_the_project_has_it(self, tpl):
        work_item_type = IssueType.objects.create(workspace=tpl.workspace, name="Bug")
        ProjectIssueType.objects.create(project=tpl.project, issue_type=work_item_type)
        Project.objects.filter(pk=tpl.project.pk).update(is_issue_type_enabled=True)

        response = tpl.clients["admin"].post(
            tpl.v1, {"name": "x", "template_data": {"type_id": str(work_item_type.id)}}, format="json"
        )
        assert response.status_code == 201
        assert response.json()["template_data"]["type"] == {"id": str(work_item_type.id), "name": "Bug"}

        IssueType.objects.filter(pk=work_item_type.pk).update(is_active=False)
        template_data = tpl.clients["admin"].get(f"{tpl.v1}{response.json()['id']}/").json()["template_data"]
        assert template_data["type"] == {}


@pytest.mark.unit
@pytest.mark.django_db
class TestWorkspacePaths:
    def test_lists_templates_where_the_caller_may_use_them(self, tpl):
        mine = make_template(tpl, name="Here")
        make_template(tpl, project=tpl.other_project, name="Admin only")
        archived = ProjectFactory(workspace=tpl.workspace, identifier="OLD")
        ProjectMember.objects.create(project=archived, workspace=tpl.workspace, member=tpl.users["member"], role=ADMIN)
        make_template(tpl, project=archived, name="Archived")
        Project.objects.filter(pk=archived.pk).update(archived_at=timezone.now())

        member = tpl.clients["member"].get(tpl.v1_workspace)
        guest = tpl.clients["guest"].get(tpl.v1_workspace)
        admin = tpl.clients["admin"].get(tpl.v1_workspace)

        assert member.status_code == 200
        assert [(row["id"], row["project"]) for row in member.json()] == [(str(mine.id), str(tpl.project.id))]
        assert guest.json() == []
        assert {row["name"] for row in admin.json()} == {"Here", "Admin only"}

    def test_creating_without_a_project_is_refused(self, tpl):
        response = tpl.clients["admin"].post(
            tpl.v1_workspace, {"name": "x", "template_data": {"name": "y"}}, format="json"
        )

        assert response.status_code == 400
        assert response.json()["error"] == PROJECT_REQUIRED

    def test_changes_and_deletes_a_template_found_by_id(self, tpl):
        template = make_template(tpl)

        got = tpl.clients["member"].get(f"{tpl.v1_workspace}{template.id}/")
        refused = tpl.clients["member"].patch(f"{tpl.v1_workspace}{template.id}/", {"name": "x"}, format="json")
        changed = tpl.clients["admin"].patch(f"{tpl.v1_workspace}{template.id}", {"name": "Renamed"}, format="json")
        deleted = tpl.clients["admin"].delete(f"{tpl.v1_workspace}{template.id}/")

        assert (got.status_code, refused.status_code, changed.status_code, deleted.status_code) == (
            200,
            403,
            200,
            204,
        )
        assert changed.json()["name"] == "Renamed"

    def test_takes_the_workspace_payloads_summary(self, tpl):
        template = make_template(tpl)

        response = tpl.clients["admin"].patch(
            f"{tpl.v1_workspace}{template.id}/", {"description_html": "<p>For bugs</p>"}, format="json"
        )

        assert response.json()["short_description"] == "For bugs"

    def test_a_template_in_a_project_the_caller_isnt_in_is_not_found(self, tpl):
        template = make_template(tpl, project=tpl.other_project)

        assert tpl.clients["member"].get(f"{tpl.v1_workspace}{template.id}/").status_code == 404
        assert tpl.clients["member"].delete(f"{tpl.v1_workspace}{template.id}/").status_code == 404
        assert WorkItemTemplate.objects.filter(pk=template.id).exists()


@pytest.mark.unit
@pytest.mark.django_db
class TestWebApp:
    def test_manages_templates_with_the_session(self, tpl):
        client = tpl.sessions["admin"]

        created = client.post(tpl.app, {"name": "Story", "template_data": full_data(tpl)}, format="json")
        listed = client.get(tpl.app)
        changed = client.patch(f"{tpl.app}{created.json()['id']}/", {"short_description": "Stories"}, format="json")
        deleted = client.delete(f"{tpl.app}{created.json()['id']}/")

        assert (created.status_code, listed.status_code, changed.status_code, deleted.status_code) == (
            201,
            200,
            200,
            204,
        )
        assert [row["name"] for row in listed.json()] == ["Story"]
        assert changed.json()["short_description"] == "Stories"

    def test_members_list_and_guests_dont(self, tpl):
        make_template(tpl)

        assert tpl.sessions["member"].get(tpl.app).status_code == 200
        assert tpl.sessions["guest"].get(tpl.app).status_code == 403
        assert tpl.sessions["member"].post(tpl.app, {"name": "x"}, format="json").status_code == 403

    def test_the_form_gets_a_template_by_id_alone(self, tpl):
        template = make_template(tpl, priority="high")
        url = f"/api/workspaces/{tpl.workspace.slug}/work-item-templates/{template.id}/"

        got = tpl.sessions["member"].get(url)

        assert got.status_code == 200
        assert (got.json()["project"], got.json()["template_data"]["priority"]) == (str(tpl.project.id), "high")
        assert tpl.sessions["guest"].get(url).status_code == 403
        assert tpl.sessions["member"].patch(url, {"name": "x"}, format="json").status_code == 405
