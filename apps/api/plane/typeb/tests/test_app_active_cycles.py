# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The workspace "Active cycles" page's endpoints in the app's API: active-cycles/ and cycles/<id>/cycle-progress/."""

from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from plane.db.models import (
    Cycle,
    CycleIssue,
    Estimate,
    EstimatePoint,
    IssueAssignee,
    IssueLabel,
    Label,
    Project,
    ProjectMember,
    State,
    UserFavorite,
    WorkspaceMember,
)
from plane.tests.factories import ProjectFactory, UserFactory
from plane.typeb.app.active_cycles import CYCLE_FIELDS
from plane.typeb.tests.helpers import ADMIN, GUEST, MEMBER, make_work_item

GROUPS = ("backlog", "unstarted", "started", "completed", "cancelled")


def session_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def make_cycle(setup, project, name, start=None, end=None, **fields):
    """A cycle in `project` from `start` to `end` days from now (None: no such date)."""
    now = timezone.now()
    return Cycle.objects.create(
        workspace=setup.workspace,
        project=project,
        owned_by=setup.users["admin"],
        name=name,
        start_date=None if start is None else now + timedelta(days=start),
        end_date=None if end is None else now + timedelta(days=end),
        **fields,
    )


def add_to_cycle(setup, cycle, state, points=None, assignees=(), labels=(), **fields):
    work_item = make_work_item(
        setup,
        setup.users["admin"],
        project=cycle.project,
        state=setup.states[state],
        estimate_point=setup.points[points] if points else None,
        **fields,
    )
    if state == "completed":
        # save() sets completed_at from the state; set it to a day of the cycle, as the burndown reads it.
        type(work_item).objects.filter(pk=work_item.pk).update(completed_at=timezone.now() - timedelta(days=1))
    CycleIssue.objects.create(workspace=setup.workspace, project=cycle.project, cycle=cycle, issue=work_item)
    for user in assignees:
        IssueAssignee.objects.create(
            workspace=setup.workspace, project=cycle.project, issue=work_item, assignee=setup.users[user]
        )
    for label in labels:
        IssueLabel.objects.create(workspace=setup.workspace, project=cycle.project, issue=work_item, label=label)
    return work_item


@pytest.fixture
def cycles(setup):
    """setup's workspace with an active cycle full of work items in each project, cycles that aren't active around
    them, and session clients. Project "Platform" (setup.project) is on Colombo time and estimates in points."""
    workspace = setup.workspace
    for name, role in (("admin", ADMIN), ("member", MEMBER), ("guest", GUEST), ("other_member", MEMBER)):
        WorkspaceMember.objects.create(workspace=workspace, member=setup.users[name], role=role)
    Project.objects.filter(pk=setup.project.pk).update(name="Platform", timezone="Asia/Colombo", cycle_view=True)
    Project.objects.filter(pk=setup.other_project.pk).update(name="Billing", cycle_view=True)
    setup.project.refresh_from_db()
    setup.other_project.refresh_from_db()

    setup.states = {
        group: State.objects.create(
            workspace=workspace, project=setup.project, name=group.title(), group=group, color="#000"
        )
        for group in GROUPS
    }
    estimate = Estimate.objects.create(workspace=workspace, project=setup.project, name="Points", type="points")
    setup.points = {
        value: EstimatePoint.objects.create(
            workspace=workspace, project=setup.project, estimate=estimate, key=key, value=str(value)
        )
        for key, value in enumerate((1, 2, 3, 5))
    }
    Project.objects.filter(pk=setup.project.pk).update(estimate=estimate)
    label = Label.objects.create(workspace=workspace, project=setup.project, name="Bug", color="#f00")

    sprint = make_cycle(setup, setup.project, "Sprint 12", start=-3, end=4)
    add_to_cycle(setup, sprint, "backlog", points=1, assignees=("member",), priority="urgent")
    add_to_cycle(setup, sprint, "unstarted", points=2, assignees=("member", "guest"), labels=(label,))
    add_to_cycle(setup, sprint, "started", points=3, assignees=("guest",), labels=(label,), priority="high")
    add_to_cycle(setup, sprint, "started", points=5)
    add_to_cycle(setup, sprint, "completed", points=3, assignees=("member",), labels=(label,))
    add_to_cycle(setup, sprint, "completed", points=2)
    add_to_cycle(setup, sprint, "cancelled", points=1, assignees=("admin",))
    # Neither counts: a draft, an archived work item, and one taken out of the cycle.
    add_to_cycle(setup, sprint, "started", points=5, is_draft=True)
    add_to_cycle(setup, sprint, "completed", points=5, archived_at=timezone.now())
    removed = add_to_cycle(setup, sprint, "started", points=5)
    CycleIssue.objects.filter(cycle=sprint, issue=removed).update(deleted_at=timezone.now())
    UserFavorite.objects.create(
        workspace=workspace,
        project=setup.project,
        user=setup.users["member"],
        entity_type="cycle",
        entity_identifier=sprint.id,
    )

    other_states = {
        group: State.objects.create(
            workspace=workspace, project=setup.other_project, name=group.title(), group=group, color="#000"
        )
        for group in ("started", "completed")
    }
    billing = make_cycle(setup, setup.other_project, "Billing week", start=-1, end=1)
    for group in ("started", "completed"):
        work_item = make_work_item(setup, setup.users["admin"], project=setup.other_project, state=other_states[group])
        CycleIssue.objects.create(workspace=workspace, project=setup.other_project, cycle=billing, issue=work_item)

    # Not active: before, after, without dates, half dated, archived, deleted.
    make_cycle(setup, setup.project, "Next sprint", start=5, end=12)
    make_cycle(setup, setup.project, "Last sprint", start=-11, end=-4)
    setup.draft = make_cycle(setup, setup.project, "Someday")
    make_cycle(setup, setup.project, "Open ended", start=-3)
    make_cycle(setup, setup.project, "Archived", start=-3, end=4, archived_at=timezone.now())
    make_cycle(setup, setup.project, "Deleted", start=-3, end=4).delete()

    setup.sprint, setup.billing = sprint, billing
    setup.session = {name: session_client(user) for name, user in setup.users.items()}
    setup.list_url = f"/api/workspaces/{workspace.slug}/active-cycles/"
    return setup


def progress_url(setup, cycle, project=None):
    project_id = (project or cycle.project).id
    return f"/api/workspaces/{setup.workspace.slug}/projects/{project_id}/cycles/{cycle.id}/cycle-progress/"


def project_url(setup, cycle, suffix):
    return f"/api/workspaces/{setup.workspace.slug}/projects/{cycle.project_id}/cycles/{suffix}"


def names(response):
    assert response.status_code == 200, response.content
    return [row["name"] for row in response.json()["results"]]


@pytest.mark.unit
@pytest.mark.django_db
class TestWorkspaceActiveCycles:
    def test_lists_the_active_cycles_of_the_callers_projects(self, cycles):
        # The admin is in both projects; Billing sorts before Platform.
        assert names(cycles.session["admin"].get(cycles.list_url)) == ["Billing week", "Sprint 12"]
        assert names(cycles.session["member"].get(cycles.list_url)) == ["Sprint 12"]

    def test_project_guests_see_their_projects_active_cycles(self, cycles):
        assert names(cycles.session["guest"].get(cycles.list_url)) == ["Sprint 12"]

    def test_leaves_out_projects_the_caller_has_left(self, cycles):
        ProjectMember.objects.filter(project=cycles.other_project, member=cycles.users["admin"]).update(is_active=False)

        assert names(cycles.session["admin"].get(cycles.list_url)) == ["Sprint 12"]

    def test_workspace_admins_see_only_their_own_projects(self, cycles):
        workspace_admin = UserFactory()
        WorkspaceMember.objects.create(workspace=cycles.workspace, member=workspace_admin, role=ADMIN)

        assert names(session_client(workspace_admin).get(cycles.list_url)) == []

    def test_refuses_people_outside_the_workspace(self, cycles):
        outsider = UserFactory()
        ProjectMember.objects.create(workspace=cycles.workspace, project=cycles.project, member=outsider, role=MEMBER)

        assert session_client(outsider).get(cycles.list_url).status_code == 403
        assert APIClient().get(cycles.list_url).status_code in (401, 403)

    def test_leaves_out_archived_projects(self, cycles):
        Project.objects.filter(pk=cycles.other_project.pk).update(archived_at=timezone.now())

        assert names(cycles.session["admin"].get(cycles.list_url)) == ["Sprint 12"]

    def test_leaves_out_projects_with_cycles_turned_off(self, cycles):
        Project.objects.filter(pk=cycles.other_project.pk).update(cycle_view=False)

        assert names(cycles.session["admin"].get(cycles.list_url)) == ["Sprint 12"]

    def test_leaves_out_another_workspaces_cycles(self, cycles):
        elsewhere = ProjectFactory(identifier="EL", cycle_view=True)
        WorkspaceMember.objects.create(workspace=elsewhere.workspace, member=cycles.users["admin"], role=ADMIN)
        ProjectMember.objects.create(
            workspace=elsewhere.workspace, project=elsewhere, member=cycles.users["admin"], role=ADMIN
        )
        Cycle.objects.create(
            workspace=elsewhere.workspace,
            project=elsewhere,
            owned_by=cycles.users["admin"],
            name="Elsewhere",
            start_date=timezone.now() - timedelta(days=1),
            end_date=timezone.now() + timedelta(days=1),
        )

        assert names(cycles.session["admin"].get(cycles.list_url)) == ["Billing week", "Sprint 12"]

    def test_leaves_out_cycles_without_both_dates_and_cycles_not_running_now(self, cycles):
        # "Someday" has no dates and "Open ended" no end date; the fixture's archived and deleted cycles and the
        # cycles before and after now aren't listed either.
        listed = names(cycles.session["member"].get(cycles.list_url))

        assert listed == ["Sprint 12"]
        Cycle.objects.filter(pk=cycles.draft.pk).update(start_date=timezone.now() - timedelta(days=1))
        assert names(cycles.session["member"].get(cycles.list_url)) == ["Sprint 12"]

    def test_a_row_is_the_projects_current_cycle_with_its_project(self, cycles):
        client = cycles.session["member"]

        row = client.get(cycles.list_url).json()["results"][0]
        projects_row = client.get(project_url(cycles, cycles.sprint, "?cycle_view=current")).json()[0]

        assert {field: row[field] for field in CYCLE_FIELDS} == {field: projects_row[field] for field in CYCLE_FIELDS}
        assert (row["total_issues"], row["completed_issues"], row["cancelled_issues"]) == (7, 2, 1)
        assert row["is_favorite"] is True
        assert row["status"] == "CURRENT"
        assignees = sorted(str(cycles.users[name].id) for name in ("admin", "member", "guest"))
        assert sorted(row["assignee_ids"]) == assignees
        assert row["start_date"].endswith("+05:30")  # in the project's time zone, as the project's list gives it
        assert row["project_detail"] == {
            "id": str(cycles.project.id),
            "name": "Platform",
            "identifier": "PG",
            "logo_props": cycles.project.logo_props,
        }

    def test_favorites_are_the_callers_own(self, cycles):
        rows = cycles.session["admin"].get(cycles.list_url).json()["results"]

        assert [row["is_favorite"] for row in rows] == [False, False]

    def test_pages_with_the_apps_cursor(self, cycles):
        client = cycles.session["admin"]

        first = client.get(cycles.list_url, {"per_page": 1}).json()
        second = client.get(cycles.list_url, {"per_page": 1, "cursor": first["next_cursor"]}).json()

        assert [row["name"] for row in first["results"]] == ["Billing week"]
        assert (first["count"], first["total_results"], first["total_pages"]) == (1, 2, 2)
        assert (first["next_page_results"], first["prev_page_results"]) == (True, False)
        assert [row["name"] for row in second["results"]] == ["Sprint 12"]
        assert (second["next_page_results"], second["prev_page_results"]) == (False, True)

    def test_refuses_a_page_size_over_100(self, cycles):
        assert cycles.session["admin"].get(cycles.list_url, {"per_page": 101}).status_code == 400


@pytest.mark.unit
@pytest.mark.django_db
class TestCycleProgress:
    def test_is_the_projects_progress_and_analytics_in_one_answer(self, cycles):
        client = cycles.session["member"]

        body = client.get(progress_url(cycles, cycles.sprint)).json()
        progress = client.get(project_url(cycles, cycles.sprint, f"{cycles.sprint.id}/progress/")).json()
        issues = client.get(project_url(cycles, cycles.sprint, f"{cycles.sprint.id}/analytics/?type=issues")).json()
        points = client.get(project_url(cycles, cycles.sprint, f"{cycles.sprint.id}/analytics/?type=points")).json()

        assert body == {**progress, "distribution": issues, "estimate_distribution": points}
        assert body["distribution"] != body["estimate_distribution"]

    def test_counts_work_items_and_points_by_state_group(self, cycles):
        body = cycles.session["member"].get(progress_url(cycles, cycles.sprint)).json()

        assert {key: body[f"{key}_issues"] for key in (*GROUPS, "total")} == {
            "backlog": 1,
            "unstarted": 1,
            "started": 2,
            "completed": 2,
            "cancelled": 1,
            "total": 7,
        }
        assert {key: body[f"{key}_estimate_points"] for key in (*GROUPS, "total")} == {
            "backlog": 1,
            "unstarted": 2,
            "started": 8,
            "completed": 5,
            "cancelled": 1,
            "total": 17,
        }
        by_assignee = {row["assignee_id"]: row for row in body["estimate_distribution"]["assignees"]}
        member = by_assignee[str(cycles.users["member"].id)]
        assert (member["total_estimates"], member["completed_estimates"]) == (6, 3)
        by_label = {row["label_name"]: row for row in body["distribution"]["labels"]}
        assert (by_label["Bug"]["total_issues"], by_label["Bug"]["completed_issues"]) == (3, 1)
        assert set(body["distribution"]["completion_chart"]) >= {str(timezone.now().date())}

    def test_a_cycle_without_dates_gets_its_counts_only(self, cycles):
        add_to_cycle(cycles, cycles.draft, "started", points=3)

        response = cycles.session["member"].get(progress_url(cycles, cycles.draft))

        assert response.status_code == 200
        body = response.json()
        assert (body["total_issues"], body["started_issues"], body["started_estimate_points"]) == (1, 1, 3)
        assert "distribution" not in body and "estimate_distribution" not in body

    def test_refuses_people_outside_the_project(self, cycles):
        # Only the admin is in Billing.
        assert cycles.session["member"].get(progress_url(cycles, cycles.billing)).status_code == 403
        assert cycles.session["admin"].get(progress_url(cycles, cycles.billing)).status_code == 200

    def test_a_cycle_of_another_project_is_not_found(self, cycles):
        # The member may read Platform, but Billing's cycle isn't Platform's.
        response = cycles.session["member"].get(progress_url(cycles, cycles.billing, project=cycles.project))

        assert response.status_code == 404

    def test_archived_cycles_and_projects_are_not_found(self, cycles):
        client = cycles.session["admin"]
        Cycle.objects.filter(pk=cycles.sprint.pk).update(archived_at=timezone.now())
        Project.objects.filter(pk=cycles.other_project.pk).update(archived_at=timezone.now())

        assert client.get(progress_url(cycles, cycles.sprint)).status_code == 404
        assert client.get(progress_url(cycles, cycles.billing)).status_code == 404
