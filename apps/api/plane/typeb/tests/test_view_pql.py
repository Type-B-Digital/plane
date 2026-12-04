# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Writing saved views' filters as PQL: the text itself, and that the PQL matches the same work items as Plane's own
view filtering does."""

from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.db.models import Q

from plane.db.models import (
    Cycle,
    CycleIssue,
    Issue,
    IssueAssignee,
    IssueLabel,
    IssueView,
    Label,
    Module,
    ModuleIssue,
    State,
)
from plane.typeb.pql import build_filter, default_scope
from plane.typeb.pql.parser import parse
from plane.typeb.pql.views import ViewFilterError, to_pql, view_pql
from plane.typeb.tests.helpers import make_work_item
from plane.utils.filters.filter_backend import ComplexFilterBackend
from plane.utils.filters.filterset import IssueFilterSet

ONE, TWO = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"


def ids(*objects):
    return ",".join(str(obj.id) for obj in objects)


@pytest.mark.unit
class TestText:
    @pytest.mark.parametrize(
        "rich,pql",
        [
            ({}, ""),
            ({"and": []}, ""),
            ({"state_id__in": [ONE, TWO]}, f'state IN ("{ONE}", "{TWO}")'),
            ({"state_id__in": f"{ONE},{TWO}"}, f'state IN ("{ONE}", "{TWO}")'),
            ({"assignee_id": ONE}, f'assignee = "{ONE}"'),
            ({"priority__in": ["high", "urgent"]}, 'priority IN ("high", "urgent")'),
            ({"state_group": "started"}, 'stateGroup = "started"'),
            ({"target_date__range": ["2026-01-01", "2026-01-31"]}, 'dueDate BETWEEN "2026-01-01" AND "2026-01-31"'),
            ({"created_at__range": "2026-01-01,2026-01-31"}, 'createdAt BETWEEN "2026-01-01" AND "2026-01-31"'),
            ({"start_date__exact": "2026-02-01"}, 'startDate = "2026-02-01"'),
            ({"is_archived": True}, "isArchived = true"),
            ({"is_draft__exact": "false"}, "isDraft = false"),
            (
                {"and": [{"label_id__in": [ONE]}, {"priority": "low"}]},
                f'label IN ("{ONE}") AND priority = "low"',
            ),
            (
                {"or": [{"label_id__in": [ONE]}, {"and": [{"cycle_id": TWO}, {"module_id__in": [ONE]}]}]},
                f'label IN ("{ONE}") OR (cycle = "{TWO}" AND module IN ("{ONE}"))',
            ),
            ({"not": {"subscriber_id__in": [ONE]}}, f'NOT (subscriber IN ("{ONE}"))'),
            ({"mention_id": ONE, "created_by_id__in": [TWO]}, f'mention = "{ONE}" AND createdBy IN ("{TWO}")'),
            ({"and": [{"project_id__in": [ONE]}, {"or": []}]}, f'project IN ("{ONE}")'),
        ],
    )
    def test_writes_each_filter_as_pql(self, rich, pql):
        assert to_pql(rich) == pql
        if pql:
            parse(pql)

    @pytest.mark.parametrize(
        "rich,reason",
        [
            ({"customproperty_123__in": ["a"]}, "customproperty_123"),
            ({"state_id__in": ["not-an-id"]}, "isn't an id"),
            ({"priority": "critical"}, "isn't one of"),
            ({"target_date__gte": "2026-01-01"}, '"gte"'),
            ({"start_date__range": ["2026-01-01"]}, "start and an end"),
            ({"created_at": "yesterday"}, "isn't a date"),
            ({"label_id__in": []}, "empty list"),
            ({"and": {"priority": "low"}}, "isn't a list"),
            ({"and": [], "priority": "low"}, "mix"),
            (["priority"], "format"),
        ],
    )
    def test_refuses_what_it_cannot_write_exactly(self, rich, reason):
        with pytest.raises(ViewFilterError) as raised:
            to_pql(rich)
        assert reason in raised.value.message

    def test_reads_legacy_filters_when_a_view_has_no_rich_ones(self):
        view = SimpleNamespace(rich_filters={}, filters={"state": [ONE], "priority": ["high"]})

        pql = view_pql(view)

        assert f'state IN ("{ONE}")' in pql
        assert 'priority IN ("high")' in pql

    def test_prefers_rich_filters(self):
        view = SimpleNamespace(rich_filters={"priority": "low"}, filters={"priority": ["high"]})

        assert view_pql(view) == 'priority = "low"'


@pytest.fixture
def board(setup):
    """Work items with different states, priorities, labels, assignees, dates, cycles and modules."""
    project, workspace, admin = setup.project, setup.workspace, setup.users["admin"]
    member = setup.users["member"]
    common = {"project": project, "workspace": workspace}
    states = {
        group: State.objects.create(name=group, group=group, color="#000", default=group == "backlog", **common)
        for group in ("backlog", "started", "completed")
    }
    labels = {name: Label.objects.create(name=name, **common) for name in ("bug", "feature")}
    cycle = Cycle.objects.create(name="Sprint", owned_by=admin, **common)
    module = Module.objects.create(name="Billing", **common)

    def item(name, state, priority="none", label=None, assignee=None, creator=admin, **fields):
        work_item = make_work_item(setup, creator, name=name, state=states[state], priority=priority, **fields)
        if label:
            IssueLabel.objects.create(issue=work_item, label=labels[label], **common)
        if assignee:
            IssueAssignee.objects.create(issue=work_item, assignee=assignee, **common)
        return work_item

    items = [
        item("A", "backlog", "high", "bug", member, target_date=date(2026, 1, 10)),
        item("B", "started", "urgent", "feature", None, start_date=date(2026, 2, 1)),
        item("C", "started", "low", "bug", admin, creator=member, target_date=date(2026, 2, 10)),
        item("D", "completed", "none", None, member, start_date=date(2026, 2, 1)),
        item("E", "backlog", "medium", "feature", admin),
    ]
    CycleIssue.objects.create(issue=items[1], cycle=cycle, **common)
    CycleIssue.objects.create(issue=items[2], cycle=cycle, **common)
    ModuleIssue.objects.create(issue=items[3], module=module, **common)
    return SimpleNamespace(states=states, labels=labels, cycle=cycle, module=module, member=member, admin=admin)


@pytest.mark.unit
@pytest.mark.django_db
class TestSameWorkItems:
    """Each view filter, applied by Plane's own filter backend and as PQL, picks the same work items."""

    # Saved views keep __in and __range values as comma-separated text, as Plane's converter writes them.
    CASES = {
        "states": lambda b: {"state_id__in": ids(b.states["started"], b.states["completed"])},
        "priority": lambda b: {"priority__in": "high,urgent"},
        "label or assignee": lambda b: {
            "or": [{"label_id__in": ids(b.labels["bug"])}, {"assignee_id": str(b.member.id)}]
        },
        "group and not label": lambda b: {
            "and": [{"state_group__in": "started,backlog"}, {"not": {"label_id__in": ids(b.labels["bug"])}}]
        },
        "due date range": lambda b: {"target_date__range": "2026-01-01,2026-01-31"},
        "start date": lambda b: {"start_date__exact": "2026-02-01"},
        "cycle or module": lambda b: {"or": [{"cycle_id__in": ids(b.cycle)}, {"module_id": str(b.module.id)}]},
        "created by": lambda b: {"created_by_id__in": ids(b.member)},
        "everything": lambda b: {},
    }

    @pytest.mark.parametrize("case", sorted(CASES))
    def test_matches_plane(self, setup, board, case):
        rich = self.CASES[case](board)
        scope = Issue.issue_objects.filter(project=setup.project)

        expected = set(
            ComplexFilterBackend()
            .filter_queryset(None, scope, SimpleNamespace(filterset_class=IssueFilterSet), filter_data=rich)
            .values_list("id", flat=True)
        )
        pql = to_pql(rich)
        # An empty query means no pql at all, as a caller would send it.
        matches, flags = (
            build_filter(pql, user=board.admin, workspace_slug=setup.workspace.slug) if pql else (Q(), set())
        )
        actual = set(
            Issue.objects.filter(project=setup.project)
            .filter(default_scope(flags) & matches)
            .values_list("id", flat=True)
        )

        assert actual == expected
        assert expected, "each case should match at least one work item"

    def test_a_list_means_all_its_values(self, setup, board):
        # Plane's filter backend reads only the last item of a list value; saved views never hold lists, and PQL takes
        # the list as the caller meant it.
        matches, flags = build_filter(
            to_pql({"priority__in": ["high", "urgent"]}), user=board.admin, workspace_slug=setup.workspace.slug
        )

        found = set(Issue.objects.filter(default_scope(flags) & matches).values_list("name", flat=True))
        assert found == {"A", "B"}

    def test_a_saved_view_with_legacy_filters(self, setup, board):
        view = IssueView.objects.create(
            workspace=setup.workspace,
            project=setup.project,
            owned_by=board.admin,
            name="Old",
            filters={"state": [str(board.states["backlog"].id)], "priority": ["high", "medium"]},
        )

        matches, flags = build_filter(view_pql(view), user=board.admin, workspace_slug=setup.workspace.slug)

        names = set(
            Issue.objects.filter(project=setup.project)
            .filter(default_scope(flags) & matches)
            .values_list("name", flat=True)
        )
        assert names == {"A", "E"}

    def test_unknown_ids_match_nothing(self, setup, board):
        matches, flags = build_filter(
            to_pql({"label_id__in": [str(uuid4())]}), user=board.admin, workspace_slug=setup.workspace.slug
        )

        assert not Issue.objects.filter(default_scope(flags) & matches).exists()
