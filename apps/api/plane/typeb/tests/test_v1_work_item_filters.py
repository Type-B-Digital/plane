# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""PQL filtering, counts and archiving of work items in the v1 API, as Plane's MCP server and SDK call them."""

from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from types import SimpleNamespace
from unittest import mock

import pytest
from django.utils import timezone

from plane.db.models import (
    Cycle,
    CycleIssue,
    Intake,
    IntakeIssue,
    Issue,
    IssueAssignee,
    IssueLabel,
    IssueRelation,
    Label,
    Module,
    ModuleIssue,
    State,
    WorkspaceMember,
)
from plane.db.models.intake import IntakeIssueStatus
from plane.typeb.tests.helpers import ADMIN, GUEST, MEMBER, make_work_item


@pytest.fixture(autouse=True)
def delay():
    with mock.patch("celery.app.task.Task.delay") as delay:
        yield delay


@pytest.fixture
def board(setup):
    """Workspace memberships, plus states, labels, cycles and a module in the test project."""
    roles = {"admin": ADMIN, "member": MEMBER, "guest": GUEST, "other_member": MEMBER}
    for name, role in roles.items():
        WorkspaceMember.objects.create(workspace=setup.workspace, member=setup.users[name], role=role)
    project, admin, now = setup.project, setup.users["admin"], timezone.now()
    groups = ("backlog", "started", "completed", "cancelled", "triage")
    return SimpleNamespace(
        states={
            group: State.objects.create(project=project, name=group, color="#000", group=group) for group in groups
        },
        labels={name: Label.objects.create(project=project, name=name) for name in ("bug", "ux")},
        cycles={
            "active": Cycle.objects.create(
                project=project,
                name="Now",
                owned_by=admin,
                start_date=now - timedelta(days=3),
                end_date=now + timedelta(days=3),
            ),
            "done": Cycle.objects.create(
                project=project,
                name="Old",
                owned_by=admin,
                start_date=now - timedelta(days=30),
                end_date=now - timedelta(days=16),
            ),
        },
        module=Module.objects.create(project=project, name="Billing"),
    )


def item(setup, board, name, state="backlog", creator=None, project=None, **fields):
    project = project or setup.project
    if project != setup.project:
        state_obj = State.objects.create(project=project, name=state, color="#000", group=state)
    else:
        state_obj = board.states[state]
    return make_work_item(setup, creator or setup.users["admin"], project=project, name=name, state=state_obj, **fields)


def ref(work_item):
    return f"{work_item.project.identifier}-{work_item.sequence_id}"


def url(setup, path="work-items/", project=None):
    workspace = f"/api/v1/workspaces/{setup.workspace.slug}/"
    return workspace + (f"projects/{(project or setup.project).id}/" if project is not False else "") + path


def names(response):
    assert response.status_code == 200, response.json()
    return sorted(row["name"] for row in response.json()["results"])


def query(setup, pql, client="admin", path=None, **params):
    return setup.clients[client].get(path or url(setup), {"pql": pql, **params})


def link(model, work_item, **fields):
    return model.objects.create(issue=work_item, project=work_item.project, **fields)


@pytest.mark.unit
@pytest.mark.django_db
class TestProjectList:
    def test_without_pql_plane_lists_as_before(self, setup, board):
        item(setup, board, "One")
        item(setup, board, "Two")
        client = setup.clients["admin"]

        plain = client.get(url(setup))
        empty_pql = client.get(url(setup), {"pql": ""})
        filtered = query(setup, 'title ~ "one"')

        assert names(plain) == names(empty_pql) == ["One", "Two"]
        assert names(filtered) == ["One"]
        assert set(filtered.json()["results"][0]) == set(plain.json()["results"][0])
        for key in ("total_count", "next_cursor", "prev_cursor", "next_page_results", "count", "total_results"):
            assert key in filtered.json()

    def test_field_conditions(self, setup, board):
        admin = setup.users["admin"]
        fix = item(setup, board, "Fix login", "started", priority="high")
        copy = item(setup, board, "Login page copy", priority="low", description_html="<p>Quarterly capex</p>")
        item(setup, board, "Ship invoices", "completed", priority="urgent")
        link(IssueAssignee, fix, assignee=admin)

        expected = {
            'priority = "high"': ["Fix login"],
            'priority IN ("high", "urgent")': ["Fix login", "Ship invoices"],
            "stateGroup IN openStates()": ["Fix login", "Login page copy"],
            "stateGroup NOT IN closedStates()": ["Fix login", "Login page copy"],
            'stateGroup = "completed"': ["Ship invoices"],
            'title ~ "LOGIN"': ["Fix login", "Login page copy"],
            'title = "fix login"': ["Fix login"],
            'text ~ "capex"': ["Login page copy"],
            "assignee = currentUser()": ["Fix login"],
            "hasNoAssignee()": ["Login page copy", "Ship invoices"],
            "assignee IS EMPTY": ["Login page copy", "Ship invoices"],
            'NOT priority = "high" AND title ~ "login"': ["Login page copy"],
            'priority = "high" OR stateGroup = "completed"': ["Fix login", "Ship invoices"],
            f'id = "{ref(copy)}"': ["Login page copy"],
            f'id = "{copy.id}"': ["Login page copy"],
            'id ~ "pg"': ["Fix login", "Login page copy", "Ship invoices"],
            f'id ~ "{ref(copy)}"': ["Login page copy"],
            'id ~ "PG-"': ["Fix login", "Login page copy", "Ship invoices"],
            'id ~ "OT"': [],
            f'state = "{board.states["started"].id}"': ["Fix login"],
            "createdBy = currentUser()": ["Fix login", "Login page copy", "Ship invoices"],
            f'createdBy != "{admin.id}"': [],
        }
        for pql, wanted in expected.items():
            assert names(query(setup, pql)) == wanted, pql

    def test_labels_cycles_and_modules(self, setup, board):
        both = item(setup, board, "Both labels")
        removed = item(setup, board, "Label removed")
        item(setup, board, "Nothing")
        for label in board.labels.values():
            link(IssueLabel, both, label=label)
        link(IssueLabel, removed, label=board.labels["bug"]).delete()
        link(CycleIssue, both, cycle=board.cycles["active"])
        link(CycleIssue, removed, cycle=board.cycles["done"])
        link(ModuleIssue, both, module=board.module)
        bug = board.labels["bug"].id

        expected = {
            f'label = "{bug}"': ["Both labels"],
            f'label NOT IN ("{bug}")': ["Label removed", "Nothing"],
            "label IS EMPTY": ["Label removed", "Nothing"],
            "hasNoLabel()": ["Label removed", "Nothing"],
            "cycle IN activeCycle()": ["Both labels"],
            "cycle = completedCycles()": ["Label removed"],
            "cycle IS EMPTY": ["Nothing"],
            f'module = "{board.module.id}"': ["Both labels"],
        }
        for pql, wanted in expected.items():
            assert names(query(setup, pql)) == wanted, pql

    def test_dates(self, setup, board):
        today = timezone.now().date()
        item(setup, board, "Late", "started", target_date=today - timedelta(days=2))
        item(setup, board, "Soon", target_date=today + timedelta(days=3))
        item(setup, board, "Done late", "completed", target_date=today - timedelta(days=5))
        stale = item(setup, board, "No date")
        Issue.objects.filter(pk=stale.pk).update(updated_at=timezone.now() - timedelta(days=40))

        expected = {
            "isOverdue()": ["Late"],
            "dueDate < today()": ["Done late", "Late"],
            "dueDate BETWEEN daysAgo(3) AND today()": ["Late"],
            "dueDate IS NULL": ["No date"],
            f'dueDate >= "{(today + timedelta(days=3)).isoformat()}"': ["Soon"],
            "updatedAt < daysAgo(30)": ["No date"],
            "createdAt >= startOfWeek() AND createdAt <= endOfDay()": ["Done late", "Late", "No date", "Soon"],
            "hasStartAndDueDates()": [],
        }
        for pql, wanted in expected.items():
            assert names(query(setup, pql)) == wanted, pql

    def test_dates_are_days_in_the_users_time_zone(self, setup, board):
        setup.users["admin"].user_timezone = "Asia/Colombo"  # UTC+05:30
        setup.users["admin"].save()
        just_after = item(setup, board, "00:30 on the 5th")
        just_before = item(setup, board, "23:30 on the 4th")
        Issue.objects.filter(pk=just_after.pk).update(created_at=datetime(2026, 1, 4, 19, 0, tzinfo=dt_timezone.utc))
        Issue.objects.filter(pk=just_before.pk).update(created_at=datetime(2026, 1, 4, 18, 0, tzinfo=dt_timezone.utc))

        assert names(query(setup, 'createdAt = "2026-01-05"')) == ["00:30 on the 5th"]
        assert names(query(setup, 'createdAt < "2026-01-05"')) == ["23:30 on the 4th"]
        assert names(query(setup, 'createdAt <= "2026-01-04"')) == ["23:30 on the 4th"]

    def test_relations(self, setup, board):
        parent = item(setup, board, "Parent")
        child = item(setup, board, "Child", parent=parent)
        blocker = item(setup, board, "Blocker")
        blocked = item(setup, board, "Blocked")
        duplicate = item(setup, board, "Duplicate")
        link(IssueRelation, blocked, related_issue=blocker, relation_type="blocked_by")
        link(IssueRelation, duplicate, related_issue=parent, relation_type="duplicate")

        expected = {
            f'childOf("{ref(parent)}")': ["Child"],
            f'parentOf("{child.id}")': ["Parent"],
            f'blockedBy("{ref(blocker)}")': ["Blocked"],
            f'blocks("{ref(blocked)}")': ["Blocker"],
            f'duplicateOf("{ref(parent)}")': ["Duplicate"],
            f'duplicateOf("{ref(duplicate)}")': ["Parent"],
            f'linkedTo("{ref(blocker)}")': ["Blocked"],
            "isSubWorkItem()": ["Child"],
            "hasChildren()": ["Parent"],
            'isTopLevel() AND NOT title ~ "b" AND NOT title ~ "dup"': ["Parent"],
        }
        for pql, wanted in expected.items():
            assert names(query(setup, pql)) == wanted, pql

    def test_archived_draft_and_intake_items_only_when_asked(self, setup, board):
        item(setup, board, "Live")
        item(setup, board, "Archived", "completed", archived_at=timezone.now().date())
        item(setup, board, "Draft", is_draft=True)
        in_intake = item(setup, board, "In intake", "triage")
        intake = Intake.objects.create(project=setup.project, name="Intake")
        IntakeIssue.objects.create(
            intake=intake, issue=in_intake, project=setup.project, status=IntakeIssueStatus.PENDING
        )

        expected = {
            'priority = "none"': ["Live"],
            "isArchived = true": ["Archived"],
            "isArchived()": ["Archived"],
            "isArchived = false": ["Live"],
            "isDraft()": ["Draft"],
            "isIntake()": ["In intake"],
        }
        for pql, wanted in expected.items():
            assert names(query(setup, pql)) == wanted, pql

    @pytest.mark.parametrize(
        ("pql", "message"),
        [
            ("priority = high", "double quotes"),
            ('flavour = "x"', 'Unknown field "flavour"'),
            ('milestone = "x"', "Milestones aren't available"),
            ('cf["x"] = "y"', "Custom properties"),
            ('assignee = "bob"', "needs a UUID"),
            ('priority = "highest"', "must be one of"),
            ('dueDate > "next week"', "YYYY-MM-DD"),
            ('childOf("PG-999")', "no work item"),
            ("today()", "can't stand alone"),
            ('priority > "high"', "doesn't support >"),
            ('assignee IN membersOf("teamspace:abc")', "Teamspaces aren't available"),
            ("dueDate < daysAgo()", "takes 1 argument"),
        ],
    )
    def test_invalid_queries_explain_themselves_under_pql(self, setup, board, pql, message):
        response = query(setup, pql)

        assert response.status_code == 400
        assert message in response.json()["pql"]

    def test_structured_filters_are_refused(self, setup, board):
        response = setup.clients["admin"].get(url(setup), {"pql": "isOverdue()", "filters": "{}"})

        assert response.status_code == 400
        assert "filters" in response.json()

    def test_restricted_guests_see_their_own_work_items(self, setup, board):
        item(setup, board, "Admin's")
        item(setup, board, "Guest's", creator=setup.users["guest"])

        assert names(query(setup, 'priority = "none"', client="guest")) == ["Guest's"]


@pytest.mark.unit
@pytest.mark.django_db
class TestCycleAndModuleLists:
    """Plane's own cycle and module lists ignore pql; ours apply it to the cycle's or module's work items."""

    def test_filters_a_cycles_and_a_modules_work_items(self, setup, board):
        high = item(setup, board, "In both, high", priority="high")
        low = item(setup, board, "In both, low", priority="low")
        item(setup, board, "Outside, high", priority="high")
        for work_item in (high, low):
            link(CycleIssue, work_item, cycle=board.cycles["active"])
            link(ModuleIssue, work_item, module=board.module)
        lists = (
            url(setup, f"cycles/{board.cycles['active'].id}/cycle-issues/"),
            url(setup, f"modules/{board.module.id}/module-issues/"),
        )

        for path in lists:
            assert names(setup.clients["admin"].get(path)) == ["In both, high", "In both, low"], path
            assert names(query(setup, 'priority = "high"', path=path)) == ["In both, high"], path
            assert query(setup, "priority = high", path=path).status_code == 400, path


@pytest.mark.unit
@pytest.mark.django_db
class TestWorkspaceList:
    def test_lists_work_items_in_projects_the_user_is_in(self, setup, board):
        item(setup, board, "Here")
        item(setup, board, "Elsewhere", project=setup.other_project)
        workspace_url = url(setup, project=False)

        assert names(query(setup, 'priority = "none"', path=workspace_url)) == ["Elsewhere", "Here"]
        assert names(query(setup, 'priority = "none"', client="member", path=workspace_url)) == ["Here"]
        assert names(setup.clients["member"].get(workspace_url)) == ["Here"]
        assert names(query(setup, f'project = "{setup.other_project.id}"', client="member", path=workspace_url)) == []

    def test_needs_workspace_membership(self, setup, board):
        WorkspaceMember.objects.filter(member=setup.users["member"]).update(is_active=False)

        assert setup.clients["member"].get(url(setup, project=False)).status_code == 403


@pytest.mark.unit
@pytest.mark.django_db
class TestCount:
    def count(self, setup, **params):
        response = setup.clients["admin"].get(url(setup, "work-items/count/", project=False), params)
        return response.status_code, response.json()

    def test_counts_and_groups(self, setup, board):
        both = item(setup, board, "A", "started", priority="high")
        bug = item(setup, board, "B", priority="high")
        item(setup, board, "C", priority="low")
        item(setup, board, "Archived", "completed", archived_at=timezone.now().date())
        for label in board.labels.values():
            link(IssueLabel, both, label=label)
        link(IssueLabel, bug, label=board.labels["bug"])
        bug_id, ux_id = str(board.labels["bug"].id), str(board.labels["ux"].id)

        assert self.count(setup) == (
            200,
            {"grouped_by": None, "sub_grouped_by": None, "total_count": 3, "grouped_counts": {}},
        )
        assert self.count(setup, group_by="priority")[1]["grouped_counts"] == {
            "high": {"count": 2},
            "low": {"count": 1},
        }
        assert self.count(setup, group_by="labels__id")[1]["grouped_counts"] == {
            bug_id: {"count": 2},
            ux_id: {"count": 1},
            "None": {"count": 1},
        }
        assert self.count(setup, group_by="priority", sub_group_by="state__group")[1]["grouped_counts"] == {
            "high": {"count": 2, "sub_grouped_counts": {"started": {"count": 1}, "backlog": {"count": 1}}},
            "low": {"count": 1, "sub_grouped_counts": {"backlog": {"count": 1}}},
        }
        scoped = f'(priority = "high") AND project = "{setup.project.id}"'
        assert self.count(setup, pql=scoped)[1]["total_count"] == 2

    @pytest.mark.parametrize(
        ("params", "message"),
        [
            ({"group_by": "milestone_id"}, "Milestones"),
            ({"group_by": "colour"}, "take one of"),
            ({"sub_group_by": "priority"}, "needs group_by"),
            ({"group_by": "priority", "sub_group_by": "priority"}, "must differ"),
        ],
    )
    def test_bad_grouping(self, setup, board, params, message):
        status, body = self.count(setup, **params)

        assert status == 400
        assert message in body["group_by"]

    def test_invalid_pql(self, setup, board):
        status, body = self.count(setup, pql="nonsense")

        assert status == 400
        assert "pql" in body


@pytest.mark.unit
@pytest.mark.django_db
class TestArchive:
    def test_lists_archived_work_items(self, setup, board):
        today = timezone.now().date()
        item(setup, board, "Live", "completed")
        item(setup, board, "Archived high", "completed", priority="high", archived_at=today)
        item(setup, board, "Archived low", "cancelled", priority="low", archived_at=today)
        archived_url = url(setup, "archived-work-items/")

        assert names(setup.clients["member"].get(archived_url)) == ["Archived high", "Archived low"]
        assert names(query(setup, 'priority = "high"', path=archived_url)) == ["Archived high"]

    def test_archives_completed_work_items_only(self, setup, board, delay):
        started = item(setup, board, "Started", "started")
        done = item(setup, board, "Done", "completed")
        client = setup.clients["member"]

        refused = client.post(url(setup, f"work-items/{started.id}/archive/"))
        archived = client.post(url(setup, f"work-items/{done.id}/archive/"))

        assert refused.status_code == 400
        assert archived.status_code == 200
        done.refresh_from_db()
        assert archived.json() == {"archived_at": str(done.archived_at)}
        assert any(call.kwargs.get("type") == "issue.activity.updated" for call in delay.call_args_list)

    def test_unarchives(self, setup, board):
        archived = item(setup, board, "Archived", "completed", archived_at=timezone.now().date())
        live = item(setup, board, "Live")
        client = setup.clients["member"]

        assert client.delete(url(setup, f"work-items/{archived.id}/unarchive/")).status_code == 204
        archived.refresh_from_db()
        assert archived.archived_at is None
        assert client.delete(url(setup, f"work-items/{live.id}/unarchive/")).status_code == 404

    def test_guests_cannot_archive(self, setup, board):
        done = item(setup, board, "Done", "completed", creator=setup.users["guest"])

        assert setup.clients["guest"].post(url(setup, f"work-items/{done.id}/archive/")).status_code == 403
