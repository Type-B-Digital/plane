# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Bulk operations on work items in the web app's API: bulk-operation-issues changes properties of many work items,
bulk-subscribe-issues follows many. Each change must follow the single edit's rules and record the same activity."""

import json
from datetime import date, timedelta
from types import SimpleNamespace
from unittest import mock
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from plane.bgtasks.issue_activities_task import issue_activity as run_issue_activity
from plane.db.models import (
    Cycle,
    CycleIssue,
    Estimate,
    EstimatePoint,
    Issue,
    IssueActivity,
    IssueAssignee,
    IssueLabel,
    IssueSubscriber,
    Label,
    Module,
    ModuleIssue,
    ProjectMember,
    State,
    WorkspaceMember,
)
from plane.tests.factories import ProjectFactory, UserFactory, WorkspaceFactory
from plane.typeb.app.bulk_operations import MAX_WORK_ITEMS
from plane.typeb.tests.helpers import ADMIN, GUEST, MEMBER, make_work_item

pytestmark = [pytest.mark.unit, pytest.mark.django_db]


def session_client(user):
    """The web app's API takes the session cookie; force_authenticate stands in for it."""
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def bulk(db):
    """A project with states, labels, an estimate, cycles and modules, and users in every role. Everyone is in the
    workspace; the outsider isn't in the project."""
    admin = UserFactory()
    workspace = WorkspaceFactory(owner=admin)
    project = ProjectFactory(workspace=workspace, identifier="BLK")
    other_project = ProjectFactory(workspace=workspace, identifier="OTH")
    users = {
        name: (admin if name == "admin" else UserFactory())
        for name in ("admin", "member", "guest", "other_guest", "workspace_admin_guest", "outsider")
    }
    workspace_roles = {
        "admin": ADMIN,
        "member": MEMBER,
        "guest": GUEST,
        "other_guest": GUEST,
        "workspace_admin_guest": ADMIN,
        "outsider": MEMBER,
    }
    project_roles = {
        "admin": ADMIN,
        "member": MEMBER,
        "guest": GUEST,
        "other_guest": GUEST,
        "workspace_admin_guest": GUEST,
    }
    for name, role in workspace_roles.items():
        WorkspaceMember.objects.create(workspace=workspace, member=users[name], role=role)
    for name, role in project_roles.items():
        ProjectMember.objects.create(project=project, workspace=workspace, member=users[name], role=role)
    ProjectMember.objects.create(project=other_project, workspace=workspace, member=admin, role=ADMIN)

    def state(name, group, project=project, **fields):
        return State.objects.create(
            project=project, workspace=workspace, name=name, group=group, color="#000", **fields
        )

    states = {
        "backlog": state("Backlog", "backlog", default=True),
        "started": state("In Progress", "started"),
        "done": state("Done", "completed"),
        "triage": state("Triage", "triage", is_triage=True),
        "other": state("Other", "started", project=other_project),
    }
    estimate = Estimate.objects.create(project=project, workspace=workspace, name="Points", type="points")
    project.estimate = estimate
    project.save()
    points = {
        value: EstimatePoint.objects.create(
            project=project, workspace=workspace, estimate=estimate, key=key, value=value
        )
        for key, value in enumerate(("1", "2", "3"))
    }
    labels = {
        name: Label.objects.create(project=project, workspace=workspace, name=name) for name in ("bug", "feature", "ui")
    }
    now = timezone.now()

    def cycle(name, start, end, project=project, **fields):
        return Cycle.objects.create(
            project=project, workspace=workspace, name=name, start_date=start, end_date=end, owned_by=admin, **fields
        )

    cycles = {
        "current": cycle("Current", now - timedelta(days=3), now + timedelta(days=10)),
        "next": cycle("Next", now + timedelta(days=11), now + timedelta(days=24)),
        "completed": cycle("Completed", now - timedelta(days=30), now - timedelta(days=16)),
        "other": cycle("Other", now, now + timedelta(days=10), project=other_project),
    }
    modules = {
        "api": Module.objects.create(project=project, workspace=workspace, name="API"),
        "web": Module.objects.create(project=project, workspace=workspace, name="Web"),
        "archived": Module.objects.create(project=project, workspace=workspace, name="Old", archived_at=now),
        "other": Module.objects.create(project=other_project, workspace=workspace, name="Other"),
    }
    base = f"/api/workspaces/{workspace.slug}/projects/{project.id}/"
    return SimpleNamespace(
        workspace=workspace,
        project=project,
        other_project=other_project,
        users=users,
        clients={name: session_client(user) for name, user in users.items()},
        states=states,
        points=points,
        labels=labels,
        cycles=cycles,
        modules=modules,
        update_url=base + "bulk-operation-issues/",
        subscribe_url=base + "bulk-subscribe-issues/",
    )


@pytest.fixture
def tasks():
    """The background tasks the endpoints queue, recorded instead of sent."""
    with (
        mock.patch("plane.typeb.app.bulk_operations.issue_activity") as issue_activity,
        mock.patch("plane.typeb.app.bulk_operations.model_activity") as model_activity,
    ):
        yield SimpleNamespace(activity=issue_activity.delay, webhooks=model_activity.delay)


@pytest.fixture
def run_activity():
    """Run issue_activity for real when the endpoint queues it, so the activity rows it writes can be checked. Its own
    notification task and Redis are stood in for."""
    with (
        mock.patch("plane.typeb.app.bulk_operations.issue_activity") as queued,
        mock.patch("plane.typeb.app.bulk_operations.model_activity"),
        mock.patch("plane.bgtasks.issue_activities_task.notifications") as notifications,
        mock.patch("plane.bgtasks.issue_activities_task.redis_instance"),
    ):
        queued.delay.side_effect = lambda **kwargs: run_issue_activity(**kwargs)
        yield notifications.delay


@pytest.fixture
def send(bulk, django_capture_on_commit_callbacks):
    """POST as one of the users, running what the endpoint queues for after its transaction commits."""

    def send(body, user="member", url=None):
        with django_capture_on_commit_callbacks(execute=True):
            return bulk.clients[user].post(url or bulk.update_url, body, format="json")

    return send


def items(bulk, count=2, creator="member", **fields):
    return [make_work_item(bulk, bulk.users[creator], **fields) for _ in range(count)]


def ids(*work_items):
    return [str(work_item.id) for work_item in work_items]


def calls(task, **match):
    """The keyword arguments of each call to ``task`` whose arguments include ``match``."""
    return [call.kwargs for call in task.call_args_list if all(call.kwargs.get(k) == v for k, v in match.items())]


def activity_payloads(tasks, work_item):
    (call,) = calls(tasks.activity, type="issue.activity.updated", issue_id=str(work_item.id))
    return json.loads(call["current_instance"]), json.loads(call["requested_data"])


def label_ids(work_item):
    return set(IssueLabel.objects.filter(issue=work_item).values_list("label_id", flat=True))


def assignee_ids(work_item):
    return set(IssueAssignee.objects.filter(issue=work_item).values_list("assignee_id", flat=True))


class TestRoutes:
    def test_the_web_app_paths_are_served(self, bulk, send, tasks):
        first, second = items(bulk)

        assert send({"issue_ids": ids(first, second), "properties": {"priority": "high"}}).status_code == 204
        assert send({"issue_ids": ids(first, second)}, url=bulk.subscribe_url).status_code == 200

    def test_only_post_is_allowed(self, bulk):
        assert bulk.clients["member"].get(bulk.update_url).status_code == 405
        assert bulk.clients["member"].get(bulk.subscribe_url).status_code == 405


class TestProperties:
    def test_state_replaces_the_state_and_records_the_change(self, bulk, send, tasks):
        first, second = items(bulk, state=bulk.states["backlog"])

        response = send({"issue_ids": ids(first, second), "properties": {"state_id": str(bulk.states["done"].id)}})

        assert response.status_code == 204
        for work_item in (first, second):
            work_item.refresh_from_db()
            assert work_item.state_id == bulk.states["done"].id
            # Issue.save() marks work items moved to a completed state as completed, as a single edit does.
            assert work_item.completed_at is not None
            assert work_item.updated_by_id == bulk.users["member"].id
            before, after = activity_payloads(tasks, work_item)
            assert before == {"state_id": str(bulk.states["backlog"].id)}
            assert after == {"state_id": str(bulk.states["done"].id)}

    def test_priority(self, bulk, send, tasks):
        first, second = items(bulk, priority="low")

        assert send({"issue_ids": ids(first, second), "properties": {"priority": "urgent"}}).status_code == 204

        assert set(Issue.objects.filter(pk__in=[first.pk, second.pk]).values_list("priority", flat=True)) == {"urgent"}
        assert activity_payloads(tasks, first) == ({"priority": "low"}, {"priority": "urgent"})

    def test_dates_are_set_and_cleared(self, bulk, send, tasks):
        first, second = items(bulk, start_date=date(2026, 12, 1), target_date=date(2026, 12, 20))

        body = {
            "issue_ids": ids(first, second),
            "properties": {"start_date": "2026-12-05", "target_date": "2026-12-31"},
        }
        assert send(body).status_code == 204
        first.refresh_from_db()
        assert (first.start_date, first.target_date) == (date(2026, 12, 5), date(2026, 12, 31))
        assert activity_payloads(tasks, first) == (
            {"start_date": "2026-12-01", "target_date": "2026-12-20"},
            {"start_date": "2026-12-05", "target_date": "2026-12-31"},
        )

        tasks.activity.reset_mock()
        assert send({"issue_ids": ids(first), "properties": {"target_date": None}}).status_code == 204
        first.refresh_from_db()
        assert (first.start_date, first.target_date) == (date(2026, 12, 5), None)
        assert activity_payloads(tasks, first) == ({"target_date": "2026-12-31"}, {"target_date": None})

    def test_estimate_point_is_set_and_cleared(self, bulk, send, tasks):
        first, second = items(bulk, estimate_point=bulk.points["1"])

        body = {"issue_ids": ids(first, second), "properties": {"estimate_point": str(bulk.points["3"].id)}}
        assert send(body).status_code == 204
        first.refresh_from_db()
        assert first.estimate_point_id == bulk.points["3"].id
        assert activity_payloads(tasks, first) == (
            {"estimate_point": str(bulk.points["1"].id)},
            {"estimate_point": str(bulk.points["3"].id)},
        )

        assert send({"issue_ids": ids(first, second), "properties": {"estimate_point": None}}).status_code == 204
        first.refresh_from_db()
        assert first.estimate_point_id is None

    def test_labels_are_added_to_the_ones_already_set(self, bulk, send, tasks):
        first, second = items(bulk)
        IssueLabel.objects.create(issue=first, label=bulk.labels["bug"], project=bulk.project, workspace=bulk.workspace)

        body = {
            "issue_ids": ids(first, second),
            "properties": {"label_ids": ids(bulk.labels["bug"], bulk.labels["ui"])},
        }
        assert send(body).status_code == 204

        assert label_ids(first) == {bulk.labels["bug"].id, bulk.labels["ui"].id}
        assert label_ids(second) == {bulk.labels["bug"].id, bulk.labels["ui"].id}
        # The activity sees only the label that was added to the first work item.
        assert activity_payloads(tasks, first) == (
            {"label_ids": [str(bulk.labels["bug"].id)]},
            {"label_ids": ids(bulk.labels["bug"], bulk.labels["ui"])},
        )
        assert activity_payloads(tasks, second) == (
            {"label_ids": []},
            {"label_ids": ids(bulk.labels["bug"], bulk.labels["ui"])},
        )

    def test_assignees_are_added_to_the_ones_already_set(self, bulk, send, tasks):
        first, second = items(bulk)
        IssueAssignee.objects.create(
            issue=first, assignee=bulk.users["admin"], project=bulk.project, workspace=bulk.workspace
        )

        body = {"issue_ids": ids(first, second), "properties": {"assignee_ids": ids(bulk.users["member"])}}
        assert send(body).status_code == 204

        assert assignee_ids(first) == {bulk.users["admin"].id, bulk.users["member"].id}
        assert assignee_ids(second) == {bulk.users["member"].id}
        assert activity_payloads(tasks, first) == (
            {"assignee_ids": [str(bulk.users["admin"].id)]},
            {"assignee_ids": ids(bulk.users["admin"], bulk.users["member"])},
        )

    def test_work_items_that_already_have_the_value_record_nothing(self, bulk, send, tasks):
        same, different = items(bulk, priority="high")
        Issue.objects.filter(pk=different.pk).update(priority="low")
        IssueLabel.objects.create(issue=same, label=bulk.labels["bug"], project=bulk.project, workspace=bulk.workspace)

        body = {
            "issue_ids": ids(same, different),
            "properties": {"priority": "high", "label_ids": ids(bulk.labels["bug"])},
        }
        assert send(body).status_code == 204

        assert calls(tasks.activity, issue_id=str(same.id)) == []
        assert calls(tasks.webhooks, model_id=str(same.id)) == []
        assert activity_payloads(tasks, different) == (
            {"priority": "low", "label_ids": []},
            {"priority": "high", "label_ids": ids(bulk.labels["bug"])},
        )

    def test_several_properties_at_once_send_one_activity_and_one_webhook_per_work_item(self, bulk, send, tasks):
        first, second = items(bulk, state=bulk.states["backlog"], priority="none")

        body = {
            "issue_ids": ids(first, second),
            "properties": {
                "state_id": str(bulk.states["started"].id),
                "priority": "medium",
                "label_ids": ids(bulk.labels["feature"]),
            },
        }
        assert send(body).status_code == 204

        for work_item in (first, second):
            assert len(calls(tasks.activity, issue_id=str(work_item.id))) == 1
            (webhook,) = calls(tasks.webhooks, model_id=str(work_item.id))
            assert webhook["model_name"] == "issue"
            assert webhook["requested_data"]["priority"] == "medium"
            assert json.loads(webhook["current_instance"])["priority"] == "none"

    def test_cycle_adds_new_work_items_and_moves_ones_from_another_cycle(self, bulk, send, tasks):
        fresh, moving, staying = items(bulk, count=3)
        CycleIssue.objects.create(
            cycle=bulk.cycles["next"], issue=moving, project=bulk.project, workspace=bulk.workspace
        )
        CycleIssue.objects.create(
            cycle=bulk.cycles["current"], issue=staying, project=bulk.project, workspace=bulk.workspace
        )

        body = {"issue_ids": ids(fresh, moving, staying), "properties": {"cycle_id": str(bulk.cycles["current"].id)}}
        assert send(body).status_code == 204

        rows = CycleIssue.objects.filter(issue__in=[fresh, moving, staying])
        assert sorted(rows.values_list("cycle_id", flat=True)) == [bulk.cycles["current"].id] * 3
        (activity,) = calls(tasks.activity, type="cycle.activity.created")
        current_instance = json.loads(activity["current_instance"])
        assert current_instance["updated_cycle_issues"] == [
            {
                "old_cycle_id": str(bulk.cycles["next"].id),
                "new_cycle_id": str(bulk.cycles["current"].id),
                "issue_id": str(moving.id),
            }
        ]
        created = json.loads(current_instance["created_cycle_issues"])
        assert [record["fields"]["issue"] for record in created] == [str(fresh.id)]

    def test_null_cycle_takes_work_items_out_of_their_cycle(self, bulk, send, tasks):
        in_cycle, not_in_cycle = items(bulk)
        CycleIssue.objects.create(
            cycle=bulk.cycles["current"], issue=in_cycle, project=bulk.project, workspace=bulk.workspace
        )

        assert send({"issue_ids": ids(in_cycle, not_in_cycle), "properties": {"cycle_id": None}}).status_code == 204

        assert not CycleIssue.objects.filter(issue=in_cycle).exists()
        (activity,) = calls(tasks.activity, type="cycle.activity.deleted")
        assert activity["issue_id"] == str(in_cycle.id)
        assert json.loads(activity["requested_data"]) == {
            "cycle_id": str(bulk.cycles["current"].id),
            "issues": [str(in_cycle.id)],
        }

    def test_modules_are_added_and_existing_links_left_alone(self, bulk, send, tasks):
        first, second = items(bulk)
        ModuleIssue.objects.create(
            module=bulk.modules["api"], issue=first, project=bulk.project, workspace=bulk.workspace
        )

        body = {
            "issue_ids": ids(first, second),
            "properties": {"module_ids": ids(bulk.modules["api"], bulk.modules["web"])},
        }
        assert send(body).status_code == 204

        for work_item in (first, second):
            linked = set(ModuleIssue.objects.filter(issue=work_item).values_list("module_id", flat=True))
            assert linked == {bulk.modules["api"].id, bulk.modules["web"].id}
        added = sorted(
            (call["issue_id"], json.loads(call["requested_data"])["module_id"])
            for call in calls(tasks.activity, type="module.activity.created")
        )
        assert added == sorted(
            [
                (str(first.id), str(bulk.modules["web"].id)),
                (str(second.id), str(bulk.modules["api"].id)),
                (str(second.id), str(bulk.modules["web"].id)),
            ]
        )


class TestValidation:
    @pytest.mark.parametrize(
        "body",
        [
            {"properties": {"priority": "high"}},
            {"issue_ids": [], "properties": {"priority": "high"}},
            {"issue_ids": "not-a-list", "properties": {"priority": "high"}},
            {"issue_ids": ["not-an-id"], "properties": {"priority": "high"}},
        ],
    )
    def test_work_item_ids_are_required(self, bulk, send, tasks, body):
        assert send(body).status_code == 400

    @pytest.mark.parametrize(
        "properties",
        [
            None,
            {},
            {"name": "Renamed"},
            {"priority": "critical"},
            {"state_id": None},
            {"state_id": "not-an-id"},
            {"start_date": "08/12/2026"},
            {"label_ids": []},
        ],
    )
    def test_properties_must_be_valid(self, bulk, send, tasks, properties):
        (work_item,) = items(bulk, count=1, priority="low")

        assert send({"issue_ids": ids(work_item), "properties": properties}).status_code == 400
        work_item.refresh_from_db()
        assert work_item.priority == "low"

    @pytest.mark.parametrize("state", ["triage", "other"])
    def test_state_must_be_a_state_of_this_project_outside_intake(self, bulk, send, tasks, state):
        (work_item,) = items(bulk, count=1, state=bulk.states["backlog"])

        response = send({"issue_ids": ids(work_item), "properties": {"state_id": str(bulk.states[state].id)}})

        assert response.status_code == 400
        work_item.refresh_from_db()
        assert work_item.state_id == bulk.states["backlog"].id

    def test_labels_must_belong_to_the_project(self, bulk, send, tasks):
        (work_item,) = items(bulk, count=1)
        other_label = Label.objects.create(project=bulk.other_project, workspace=bulk.workspace, name="elsewhere")

        body = {"issue_ids": ids(work_item), "properties": {"label_ids": ids(bulk.labels["bug"], other_label)}}
        response = send(body)

        assert response.status_code == 400
        assert response.json()["label_ids"] == ids(other_label)
        assert label_ids(work_item) == set()

    @pytest.mark.parametrize("user", ["guest", "outsider"])
    def test_assignees_must_be_members_or_admins_of_the_project(self, bulk, send, tasks, user):
        (work_item,) = items(bulk, count=1)

        response = send({"issue_ids": ids(work_item), "properties": {"assignee_ids": ids(bulk.users[user])}})

        assert response.status_code == 400
        assert response.json()["assignee_ids"] == ids(bulk.users[user])
        assert assignee_ids(work_item) == set()

    def test_estimate_point_must_be_of_the_projects_estimate(self, bulk, send, tasks):
        (work_item,) = items(bulk, count=1)
        old = Estimate.objects.create(project=bulk.project, workspace=bulk.workspace, name="Old", type="points")
        old_point = EstimatePoint.objects.create(
            project=bulk.project, workspace=bulk.workspace, estimate=old, key=0, value="5"
        )

        assert (
            send({"issue_ids": ids(work_item), "properties": {"estimate_point": str(old_point.id)}}).status_code == 400
        )

    @pytest.mark.parametrize("module", ["archived", "other"])
    def test_modules_must_be_active_modules_of_the_project(self, bulk, send, tasks, module):
        (work_item,) = items(bulk, count=1)

        response = send({"issue_ids": ids(work_item), "properties": {"module_ids": ids(bulk.modules[module])}})

        assert response.status_code == 400
        assert not ModuleIssue.objects.filter(issue=work_item).exists()

    def test_cycle_must_be_a_cycle_of_the_project(self, bulk, send, tasks):
        (work_item,) = items(bulk, count=1)

        assert (
            send({"issue_ids": ids(work_item), "properties": {"cycle_id": str(bulk.cycles["other"].id)}}).status_code
            == 400
        )

    def test_a_completed_cycle_takes_no_work_items(self, bulk, send, tasks):
        (work_item,) = items(bulk, count=1)

        response = send({"issue_ids": ids(work_item), "properties": {"cycle_id": str(bulk.cycles["completed"].id)}})

        assert response.status_code == 400
        assert "completed" in response.json()["error"]
        assert not CycleIssue.objects.filter(issue=work_item).exists()

    def test_start_date_cant_be_after_a_due_date_the_work_item_keeps(self, bulk, send, tasks):
        early, late = items(bulk, priority="low")
        Issue.objects.filter(pk=early.pk).update(target_date=date(2026, 12, 10))
        Issue.objects.filter(pk=late.pk).update(target_date=date(2026, 12, 31))

        body = {"issue_ids": ids(early, late), "properties": {"start_date": "2026-12-15", "priority": "high"}}
        response = send(body)

        assert response.status_code == 400
        assert response.json()["error_code"] == 4101
        assert response.json()["issue_ids"] == ids(early)
        # Nothing changed, not even on the work item whose dates were fine.
        late.refresh_from_db()
        assert (late.start_date, late.priority) == (None, "low")
        assert tasks.activity.call_count == 0

    @pytest.mark.parametrize(
        "properties, error_code",
        [
            ({"target_date": "2026-12-01"}, 4102),
            ({"start_date": "2026-12-20", "target_date": "2026-12-10"}, 4100),
        ],
    )
    def test_a_due_date_before_the_start_date_is_refused(self, bulk, send, tasks, properties, error_code):
        (work_item,) = items(bulk, count=1, start_date=date(2026, 12, 5))

        response = send({"issue_ids": ids(work_item), "properties": properties})

        assert response.status_code == 400
        assert response.json()["error_code"] == error_code
        work_item.refresh_from_db()
        assert work_item.target_date is None

    def test_at_most_a_thousand_work_items(self, bulk, send, tasks):
        body = {"issue_ids": [str(uuid4()) for _ in range(MAX_WORK_ITEMS + 1)], "properties": {"priority": "high"}}

        assert send(body).status_code == 400

    def test_repeated_ids_count_once(self, bulk, send, tasks):
        (work_item,) = items(bulk, count=1, priority="low")

        assert send({"issue_ids": ids(work_item, work_item), "properties": {"priority": "high"}}).status_code == 204
        assert len(calls(tasks.activity, issue_id=str(work_item.id))) == 1


class TestWhichWorkItems:
    """Like a single edit, a bulk edit leaves out archived work items, drafts, intake and other projects' work items,
    and refuses the whole request if any is named."""

    @pytest.mark.parametrize("kind", ["archived", "draft", "triage", "other_project", "unknown"])
    def test_a_work_item_that_cant_be_edited_refuses_the_request(self, bulk, send, tasks, kind):
        (editable,) = items(bulk, count=1, priority="low")
        if kind == "unknown":
            blocked_id = str(uuid4())
        else:
            fields = {
                "archived": {"archived_at": date(2026, 12, 1)},
                "draft": {"is_draft": True},
                "triage": {"state": bulk.states["triage"]},
                "other_project": {"project": bulk.other_project, "state": bulk.states["other"]},
            }[kind]
            blocked_id = str(make_work_item(bulk, bulk.users["member"], **fields).id)

        response = send({"issue_ids": [str(editable.id), blocked_id], "properties": {"priority": "high"}})

        assert response.status_code == 400
        assert response.json()["issue_ids"] == [blocked_id]
        editable.refresh_from_db()
        assert editable.priority == "low"

    def test_an_archived_project_cant_be_edited(self, bulk, send, tasks):
        (work_item,) = items(bulk, count=1, priority="low")
        bulk.project.archived_at = timezone.now()
        bulk.project.save()

        assert send({"issue_ids": ids(work_item), "properties": {"priority": "high"}}).status_code == 400
        work_item.refresh_from_db()
        assert work_item.priority == "low"


class TestPermissions:
    """The single edit's rules: project admins and members edit any work item, guests the ones they created, and only
    admins and members change cycles and modules."""

    @pytest.mark.parametrize("user", ["admin", "member", "workspace_admin_guest"])
    def test_admins_members_and_workspace_admins_edit_any_work_item(self, bulk, send, tasks, user):
        work_items = items(bulk, creator="other_guest", priority="low")

        assert send({"issue_ids": ids(*work_items), "properties": {"priority": "high"}}, user=user).status_code == 204
        assert set(Issue.objects.filter(pk__in=[w.pk for w in work_items]).values_list("priority", flat=True)) == {
            "high"
        }

    def test_a_guest_edits_the_work_items_they_created(self, bulk, send, tasks):
        work_items = items(bulk, creator="guest", priority="low")

        assert (
            send({"issue_ids": ids(*work_items), "properties": {"priority": "high"}}, user="guest").status_code == 204
        )
        assert set(Issue.objects.filter(pk__in=[w.pk for w in work_items]).values_list("priority", flat=True)) == {
            "high"
        }

    def test_a_guest_cant_edit_other_peoples_work_items(self, bulk, send, tasks):
        (own,) = items(bulk, count=1, creator="guest", priority="low")
        (other,) = items(bulk, count=1, creator="member", priority="low")

        response = send({"issue_ids": ids(own, other), "properties": {"priority": "high"}}, user="guest")

        assert response.status_code == 403
        assert response.json()["issue_ids"] == ids(other)
        own.refresh_from_db()
        assert own.priority == "low"

    @pytest.mark.parametrize("properties", ["cycle", "modules"])
    def test_a_guest_cant_change_cycles_or_modules(self, bulk, send, tasks, properties):
        (own,) = items(bulk, count=1, creator="guest")
        change = (
            {"cycle_id": str(bulk.cycles["current"].id)}
            if properties == "cycle"
            else {"module_ids": ids(bulk.modules["api"])}
        )

        assert send({"issue_ids": ids(own), "properties": change}, user="guest").status_code == 403
        assert not CycleIssue.objects.filter(issue=own).exists()
        assert not ModuleIssue.objects.filter(issue=own).exists()

    def test_someone_outside_the_project_cant_edit(self, bulk, send, tasks):
        work_items = items(bulk)

        assert (
            send({"issue_ids": ids(*work_items), "properties": {"priority": "high"}}, user="outsider").status_code
            == 403
        )

    def test_an_inactive_project_member_cant_edit(self, bulk, send, tasks):
        work_items = items(bulk)
        ProjectMember.objects.filter(project=bulk.project, member=bulk.users["member"]).update(is_active=False)

        assert send({"issue_ids": ids(*work_items), "properties": {"priority": "high"}}).status_code == 403

    def test_a_guest_who_left_the_workspace_cant_edit_their_work_items(self, bulk, send, tasks):
        work_items = items(bulk, creator="guest")
        WorkspaceMember.objects.filter(workspace=bulk.workspace, member=bulk.users["guest"]).update(is_active=False)

        assert (
            send({"issue_ids": ids(*work_items), "properties": {"priority": "high"}}, user="guest").status_code == 403
        )

    def test_signed_out_requests_are_refused(self, bulk):
        assert APIClient().post(bulk.update_url, {}, format="json").status_code in (401, 403)
        assert APIClient().post(bulk.subscribe_url, {}, format="json").status_code in (401, 403)


class TestActivityFeed:
    """issue_activity run for real: a bulk edit leaves the same activity rows a single edit would."""

    def test_each_property_change_is_in_each_work_items_activity(self, bulk, send, run_activity):
        first, second = items(bulk, state=bulk.states["backlog"], priority="low")
        properties = {
            "state_id": str(bulk.states["started"].id),
            "priority": "high",
            "start_date": "2026-12-08",
            "target_date": "2026-12-18",
            "estimate_point": str(bulk.points["2"].id),
            "label_ids": ids(bulk.labels["bug"]),
            "assignee_ids": ids(bulk.users["admin"]),
        }

        assert send({"issue_ids": ids(first, second), "properties": properties}).status_code == 204

        for work_item in (first, second):
            rows = IssueActivity.objects.filter(issue=work_item, actor=bulk.users["member"])
            assert {row.field: row.new_value for row in rows} == {
                "state": "In Progress",
                "priority": "high",
                "start_date": "2026-12-08",
                "target_date": "2026-12-18",
                "estimate_points": "2",
                "labels": "bug",
                "assignees": bulk.users["admin"].display_name,
            }
            assert len({row.epoch for row in rows}) == 1
            # As with a single edit, a new assignee follows the work item.
            assert IssueSubscriber.objects.filter(issue=work_item, subscriber=bulk.users["admin"]).exists()
        # Each work item's activity goes to the notification task, as a single edit's does.
        assert {call.kwargs["issue_id"] for call in run_activity.call_args_list} == set(ids(first, second))

    def test_cycle_and_module_changes_are_in_the_activity(self, bulk, send, run_activity):
        first, second = items(bulk)
        CycleIssue.objects.create(
            cycle=bulk.cycles["next"], issue=second, project=bulk.project, workspace=bulk.workspace
        )

        body = {
            "issue_ids": ids(first, second),
            "properties": {"cycle_id": str(bulk.cycles["current"].id), "module_ids": ids(bulk.modules["api"])},
        }
        assert send(body).status_code == 204

        cycles = {row.issue_id: row for row in IssueActivity.objects.filter(field="cycles")}
        assert (cycles[first.id].verb, cycles[first.id].new_value) == ("created", "Current")
        assert (cycles[second.id].verb, cycles[second.id].old_value, cycles[second.id].new_value) == (
            "updated",
            "Next",
            "Current",
        )
        modules = IssueActivity.objects.filter(field="modules", new_value="API")
        assert set(modules.values_list("issue_id", flat=True)) == {first.id, second.id}

        assert send({"issue_ids": ids(first), "properties": {"cycle_id": None}}).status_code == 204
        removed = IssueActivity.objects.get(issue=first, field="cycles", verb="deleted")
        assert removed.old_value == "Current"

    def test_clearing_an_estimate_is_in_the_activity(self, bulk, send, run_activity):
        (work_item,) = items(bulk, count=1, estimate_point=bulk.points["3"])

        assert send({"issue_ids": ids(work_item), "properties": {"estimate_point": None}}).status_code == 204

        row = IssueActivity.objects.get(issue=work_item, field="estimate_points")
        assert (row.verb, row.old_value, row.new_value) == ("removed", "3", None)


class TestSubscribe:
    def test_subscribes_to_each_work_item_once(self, bulk, send):
        first, second = items(bulk, creator="admin")
        IssueSubscriber.objects.create(
            issue=first, subscriber=bulk.users["member"], project=bulk.project, workspace=bulk.workspace
        )

        response = send({"issue_ids": ids(first, second)}, url=bulk.subscribe_url)

        assert response.status_code == 200
        assert response.json() == {"subscribed": 1, "already_subscribed": 1}
        for work_item in (first, second):
            assert IssueSubscriber.objects.filter(issue=work_item, subscriber=bulk.users["member"]).count() == 1

    def test_archived_work_items_can_be_followed(self, bulk, send):
        (work_item,) = items(bulk, count=1, archived_at=date(2026, 12, 1))

        assert send({"issue_ids": ids(work_item)}, url=bulk.subscribe_url).status_code == 200
        assert IssueSubscriber.objects.filter(issue=work_item, subscriber=bulk.users["member"]).exists()

    def test_work_items_must_be_in_the_project(self, bulk, send):
        (own,) = items(bulk, count=1)
        elsewhere = make_work_item(bulk, bulk.users["admin"], project=bulk.other_project, state=bulk.states["other"])

        response = send({"issue_ids": ids(own, elsewhere)}, url=bulk.subscribe_url)

        assert response.status_code == 400
        assert response.json()["issue_ids"] == ids(elsewhere)
        assert not IssueSubscriber.objects.filter(subscriber=bulk.users["member"]).exists()

    def test_a_guest_follows_only_their_own_work_items_unless_the_project_shows_guests_everything(self, bulk, send):
        (own,) = items(bulk, count=1, creator="guest")
        (other,) = items(bulk, count=1, creator="member")

        response = send({"issue_ids": ids(own, other)}, url=bulk.subscribe_url, user="guest")
        assert response.status_code == 403
        assert response.json()["issue_ids"] == ids(other)
        assert not IssueSubscriber.objects.filter(subscriber=bulk.users["guest"]).exists()

        assert send({"issue_ids": ids(own)}, url=bulk.subscribe_url, user="guest").status_code == 200

        bulk.project.guest_view_all_features = True
        bulk.project.save()
        assert send({"issue_ids": ids(other)}, url=bulk.subscribe_url, user="guest").status_code == 200

    def test_someone_outside_the_project_cant_follow(self, bulk, send):
        work_items = items(bulk)

        assert send({"issue_ids": ids(*work_items)}, url=bulk.subscribe_url, user="outsider").status_code == 403

    def test_work_item_ids_are_required(self, bulk, send):
        assert send({"issue_ids": []}, url=bulk.subscribe_url).status_code == 400


class TestBulkDelete:
    """Plane's own bulk-delete-issues, which the toolbar's delete calls. Type B makes it record each deletion, as
    deleting one work item does."""

    def url(self, bulk):
        return bulk.update_url.replace("bulk-operation-issues", "bulk-delete-issues")

    def test_each_deleted_work_item_is_in_the_activity(self, bulk):
        first, second = items(bulk)

        with mock.patch("plane.app.views.issue.base.issue_activity") as activity:
            response = bulk.clients["admin"].delete(self.url(bulk), {"issue_ids": ids(first, second)}, format="json")

        assert response.status_code == 200
        assert not Issue.objects.filter(pk__in=[first.pk, second.pk]).exists()
        deleted = [call.kwargs for call in activity.delay.call_args_list]
        assert sorted(call["issue_id"] for call in deleted) == sorted(ids(first, second))
        assert {call["type"] for call in deleted} == {"issue.activity.deleted"}
        assert all(call["actor_id"] == str(bulk.users["admin"].id) for call in deleted)

    def test_only_project_admins_bulk_delete(self, bulk):
        work_items = items(bulk)

        with mock.patch("plane.app.views.issue.base.issue_activity") as activity:
            response = bulk.clients["member"].delete(self.url(bulk), {"issue_ids": ids(*work_items)}, format="json")

        assert response.status_code == 403
        assert Issue.objects.filter(pk__in=[w.pk for w in work_items]).count() == 2
        assert activity.delay.call_count == 0
