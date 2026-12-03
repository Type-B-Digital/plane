# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Turns a PQL syntax tree into a Django filter (a Q) on work items.

Fields, functions and their meaning follow the reference Plane's MCP server gives models. Fields for features this
edition doesn't have (milestones, teamspaces, custom properties) are refused with a message saying so, rather than
matching nothing.

Multi-valued fields (assignees, labels, modules, cycles, mentions, subscribers) are tested with EXISTS subqueries
on their link tables, which leave out removed links (soft-deleted rows) and never duplicate a work item.

Dates are read in the requesting user's time zone. A date compared with a date-and-time field covers the whole
day: createdAt = "2026-01-05" matches anything created that day, and createdAt <= "2026-01-05" includes it.
"""

import calendar
import uuid
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from dateutil.relativedelta import relativedelta
from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from plane.db.models import (
    Cycle,
    CycleIssue,
    IntakeIssue,
    Issue,
    IssueAssignee,
    IssueLabel,
    IssueMention,
    IssueRelation,
    IssueSubscriber,
    ModuleIssue,
    ProjectMember,
    WorkspaceMember,
)
from plane.db.models.intake import IntakeIssueStatus
from plane.typeb.pql.parser import And, Call, Condition, Literal, Not, Or, PQLError, Predicate, parse

PRIORITIES = ("urgent", "high", "medium", "low", "none")
STATE_GROUPS = ("backlog", "unstarted", "started", "completed", "cancelled")
STATE_GROUP_FUNCTIONS = {
    "openstates": ("backlog", "unstarted", "started"),
    "closedstates": ("completed", "cancelled"),
    "activestates": ("unstarted", "started"),
}
OPEN_STATE_GROUPS = STATE_GROUP_FUNCTIONS["openstates"]

EQUALITY = ("=", "!=", "in", "not in")
NULL_TESTS = ("is null", "is not null", "is empty", "is not empty")
RANGE = ("=", "!=", ">", ">=", "<", "<=", "between")
LOOKUPS = {"=": "exact", ">": "gt", ">=": "gte", "<": "lt", "<=": "lte"}

# Flags a query can turn on; without them a query leaves out what the app's lists leave out.
ARCHIVED, DRAFT, INTAKE = "isArchived", "isDraft", "isIntake"

DATE_FIELDS = {
    "duedate": ("target_date", False),
    "startdate": ("start_date", False),
    "createdat": ("created_at", True),
    "updatedat": ("updated_at", True),
}
FOREIGN_KEY_FIELDS = {
    "state": ("state_id", "uuid"),
    "project": ("project_id", "uuid"),
    "createdby": ("created_by_id", "user"),
    "type": ("type_id", "uuid"),
}
LINKED_FIELDS = {
    "assignee": (IssueAssignee, "assignee_id", "user"),
    "label": (IssueLabel, "label_id", "uuid"),
    "module": (ModuleIssue, "module_id", "uuid"),
    "cycle": (CycleIssue, "cycle_id", "cycle"),
    "mention": (IssueMention, "mention_id", "user"),
    "subscriber": (IssueSubscriber, "subscriber_id", "user"),
}
UNAVAILABLE_FIELDS = {"milestone": "Milestones", "teamspaceproject": "Teamspaces"}
FIELD_NAMES = (
    "priority, stateGroup, isDraft, isArchived, title, text, id, dueDate, startDate, createdAt, updatedAt, "
    "assignee, state, label, cycle, module, project, createdBy, type, mention, subscriber"
)
DATE_FUNCTION_NAMES = (
    "today(), now(), startOfDay(), endOfDay(), startOfWeek(), endOfWeek(), startOfMonth(), endOfMonth(), "
    "startOfYear(), endOfYear(), daysAgo(n), daysFromNow(n), weeksAgo(n), weeksFromNow(n), monthsAgo(n), "
    "monthsFromNow(n)"
)
PREDICATE_NAMES = (
    "isOverdue(), hasNoAssignee(), hasNoLabel(), isTopLevel(), isSubWorkItem(), isEpic(), hasChildren(), "
    "hasStartAndDueDates(), isDraft(), isArchived(), isIntake(), childOf(id), parentOf(id), linkedTo(id), "
    "blockedBy(id), blocks(id), duplicateOf(id)"
)
MAX_FUNCTION_OFFSET = 36500


def linked(model, **filters):
    """Work items with a (not removed) row in the link table `model` matching `filters`."""
    return Q(Exists(model.objects.filter(issue_id=OuterRef("pk"), **filters)))


def default_scope(flags):
    """What a query leaves out unless it mentions it: archived, draft and intake work items."""
    scope = Q()
    if ARCHIVED not in flags:
        scope &= Q(archived_at__isnull=True)
    if DRAFT not in flags:
        scope &= Q(is_draft=False)
    if INTAKE not in flags:
        scope &= ~Q(state__group="triage")
    return scope


def user_timezone(user):
    try:
        return ZoneInfo(user.user_timezone or "UTC")
    except (ValueError, KeyError):
        return ZoneInfo("UTC")


def first_weekday(user):
    """The user's first day of the week as a Python weekday (Monday 0). Plane stores Sunday as 0."""
    try:
        start = user.profile.start_of_the_week
    except ObjectDoesNotExist:
        start = 0  # Sunday, Plane's default
    return (start - 1) % 7


class FilterBuilder:
    def __init__(self, *, user, workspace_slug, now=None):
        self.user = user
        self.workspace_slug = workspace_slug
        self.tz = user_timezone(user)
        self.now = (now or timezone.now()).astimezone(self.tz)
        self.today = self.now.date()
        self.week_start = first_weekday(user)
        self.flags = set()

    def build(self, text):
        return self.node(parse(text))

    # Tree

    def node(self, node):
        if isinstance(node, Or):
            result = Q()
            for operand in node.operands:
                result |= self.node(operand)
            return result
        if isinstance(node, And):
            result = Q()
            for operand in node.operands:
                result &= self.node(operand)
            return result
        if isinstance(node, Not):
            return ~self.node(node.operand)
        if isinstance(node, Predicate):
            return self.predicate(node.call)
        return self.condition(node)

    def condition(self, condition: Condition):
        key = condition.field.lower()
        if key.startswith("cf["):
            raise PQLError("Custom properties (cf[...]) aren't available in this edition of Plane.")
        if key in UNAVAILABLE_FIELDS:
            raise PQLError(f"{UNAVAILABLE_FIELDS[key]} aren't available in this edition of Plane.")
        if key == "priority":
            return self.choice(condition, "priority", PRIORITIES, {})
        if key == "stategroup":
            return self.choice(condition, "state__group", STATE_GROUPS, STATE_GROUP_FUNCTIONS)
        if key == "isdraft":
            self.flags.add(DRAFT)
            return self.boolean(condition, Q(is_draft=True))
        if key == "isarchived":
            self.flags.add(ARCHIVED)
            return self.boolean(condition, Q(archived_at__isnull=False))
        if key == "title":
            return self.title(condition)
        if key == "text":
            self.require(condition, ("~",))
            value = self.text(condition.values[0], condition.field)
            return Q(name__icontains=value) | Q(description_stripped__icontains=value)
        if key == "id":
            return self.identifier(condition)
        if key in DATE_FIELDS:
            return self.dates(condition, *DATE_FIELDS[key])
        if key in FOREIGN_KEY_FIELDS:
            column, kind = FOREIGN_KEY_FIELDS[key]
            self.require(condition, EQUALITY + NULL_TESTS)
            if condition.operator in NULL_TESTS:
                return self.null_test(condition, Q(**{f"{column}__isnull": True}))
            return self.equality(condition, Q(**{f"{column}__in": self.ids(condition, kind)}))
        if key in LINKED_FIELDS:
            model, column, kind = LINKED_FIELDS[key]
            self.require(condition, EQUALITY + NULL_TESTS)
            if condition.operator in NULL_TESTS:
                return self.null_test(condition, ~linked(model))
            return self.equality(condition, linked(model, **{f"{column}__in": self.ids(condition, kind)}))
        raise PQLError(f'Unknown field "{condition.field}". Fields: {FIELD_NAMES}.')

    # Operators

    def require(self, condition, operators):
        if condition.operator not in operators:
            allowed = ", ".join(operator.upper() for operator in operators)
            raise PQLError(f"{condition.field} doesn't support {condition.operator.upper()}. Use {allowed}.")

    def equality(self, condition, matches):
        return ~matches if condition.operator in ("!=", "not in") else matches

    def null_test(self, condition, is_empty):
        return is_empty if condition.operator in ("is null", "is empty") else ~is_empty

    # Field kinds

    def choice(self, condition, column, allowed, functions):
        self.require(condition, EQUALITY)
        values = []
        for value in condition.values:
            if isinstance(value, Call) and value.name.lower() in functions:
                self.arguments(value, 0)
                values.extend(functions[value.name.lower()])
                continue
            text = self.text(value, condition.field).lower()
            if text not in allowed:
                options = ", ".join(f'"{option}"' for option in allowed)
                raise PQLError(f'{condition.field} must be one of {options}, not "{text}".')
            values.append(text)
        return self.equality(condition, Q(**{f"{column}__in": values}))

    def boolean(self, condition, when_true):
        self.require(condition, ("=", "!="))
        value = condition.values[0]
        if not (isinstance(value, Literal) and isinstance(value.value, bool)):
            raise PQLError(f"{condition.field} takes true or false, without quotes.")
        wanted = value.value if condition.operator == "=" else not value.value
        return when_true if wanted else ~when_true

    def title(self, condition):
        self.require(condition, ("~",) + EQUALITY)
        if condition.operator == "~":
            return Q(name__icontains=self.text(condition.values[0], condition.field))
        matches = Q()
        for value in condition.values:
            matches |= Q(name__iexact=self.text(value, condition.field))
        return self.equality(condition, matches)

    def identifier(self, condition):
        self.require(condition, ("~",) + EQUALITY)
        if condition.operator == "~":
            text = self.text(condition.values[0], condition.field)
            project, dash, number = text.rpartition("-")
            if dash and project and (number.isdigit() or not number):
                prefix = Q(project__identifier__iexact=project)
                return prefix & Q(sequence_id__startswith=number) if number else prefix
            return Q(project__identifier__istartswith=text)
        matches = Q()
        for value in condition.values:
            matches |= self.work_item_q(self.text(value, condition.field))
        return self.equality(condition, matches)

    def dates(self, condition, column, is_datetime):
        self.require(condition, RANGE + NULL_TESTS)
        if condition.operator in NULL_TESTS:
            return self.null_test(condition, Q(**{f"{column}__isnull": True}))
        if condition.operator == "between":
            low, high = (self.date_value(value, condition.field) for value in condition.values)
            after_low = self.compare_date(column, ">=", low, is_datetime)
            return after_low & self.compare_date(column, "<=", high, is_datetime)
        value = self.date_value(condition.values[0], condition.field)
        if condition.operator == "!=":
            return ~self.compare_date(column, "=", value, is_datetime)
        return self.compare_date(column, condition.operator, value, is_datetime)

    def compare_date(self, column, operator, value, is_datetime):
        if isinstance(value, datetime):
            if is_datetime:
                return Q(**{f"{column}__{LOOKUPS[operator]}": value})
            value = value.astimezone(self.tz).date()
        if not is_datetime:
            return Q(**{f"{column}__{LOOKUPS[operator]}": value})
        # A day against a date-and-time field: the day runs from its midnight to the next, in the user's time zone.
        start = datetime.combine(value, time.min, tzinfo=self.tz)
        end = datetime.combine(value + timedelta(days=1), time.min, tzinfo=self.tz)
        if operator == "=":
            return Q(**{f"{column}__gte": start, f"{column}__lt": end})
        bound = {">": ("gte", end), ">=": ("gte", start), "<": ("lt", start), "<=": ("lt", end)}[operator]
        return Q(**{f"{column}__{bound[0]}": bound[1]})

    # Values

    def text(self, value, field):
        if isinstance(value, Literal) and isinstance(value.value, str):
            return value.value
        raise PQLError(f"{field} takes a quoted text value.")

    def uuid(self, value, field):
        text = self.text(value, field)
        try:
            return uuid.UUID(text)
        except ValueError:
            raise PQLError(
                f'{field} needs a UUID, not "{text}". Look the id up with the matching list tool first.'
            ) from None

    def arguments(self, call, count):
        if len(call.args) != count:
            raise PQLError(f"{call.name}() takes {count} argument{'' if count == 1 else 's'}.")
        return call.args

    def offset(self, call):
        (value,) = self.arguments(call, 1)
        if not (isinstance(value, Literal) and isinstance(value.value, int) and not isinstance(value.value, bool)):
            raise PQLError(f"{call.name}() takes a whole number, as in {call.name}(7).")
        if abs(value.value) > MAX_FUNCTION_OFFSET:
            raise PQLError(f"{call.name}() takes a number up to {MAX_FUNCTION_OFFSET}.")
        return value.value

    def date_value(self, value, field):
        if isinstance(value, Literal):
            text = self.text(value, field)
            try:
                if len(text) == 10:
                    return date.fromisoformat(text)
                parsed = datetime.fromisoformat(text)
                return parsed if parsed.tzinfo else parsed.replace(tzinfo=self.tz)
            except ValueError:
                raise PQLError(
                    f'{field} takes a date as "YYYY-MM-DD" or a date function such as today(), not "{text}".'
                ) from None
        name = value.name.lower()
        today = self.today
        if name in ("today", "now", "startofday", "endofday"):
            self.arguments(value, 0)
            return self.now if name == "now" else today
        if name in ("startofweek", "endofweek"):
            self.arguments(value, 0)
            start = today - timedelta(days=(today.weekday() - self.week_start) % 7)
            return start if name == "startofweek" else start + timedelta(days=6)
        if name in ("startofmonth", "endofmonth"):
            self.arguments(value, 0)
            last_day = calendar.monthrange(today.year, today.month)[1]
            return today.replace(day=1 if name == "startofmonth" else last_day)
        if name in ("startofyear", "endofyear"):
            self.arguments(value, 0)
            return date(today.year, 1, 1) if name == "startofyear" else date(today.year, 12, 31)
        offsets = {
            "daysago": lambda n: -relativedelta(days=n),
            "daysfromnow": lambda n: relativedelta(days=n),
            "weeksago": lambda n: -relativedelta(weeks=n),
            "weeksfromnow": lambda n: relativedelta(weeks=n),
            "monthsago": lambda n: -relativedelta(months=n),
            "monthsfromnow": lambda n: relativedelta(months=n),
        }
        if name in offsets:
            return today + offsets[name](self.offset(value))
        raise PQLError(f"{value.name}() isn't a date function. Use {DATE_FUNCTION_NAMES}.")

    def ids(self, condition, kind):
        ids = []
        for value in condition.values:
            if isinstance(value, Call):
                ids.extend(self.id_function(value, condition.field, kind))
            else:
                ids.append(self.uuid(value, condition.field))
        return ids

    def id_function(self, call, field, kind):
        name = call.name.lower()
        if kind == "user" and name == "currentuser":
            self.arguments(call, 0)
            return [self.user.id]
        if kind == "user" and name == "workspacemembers":
            self.arguments(call, 0)
            return list(
                WorkspaceMember.objects.filter(workspace__slug=self.workspace_slug, is_active=True).values_list(
                    "member_id", flat=True
                )
            )
        if kind == "user" and name == "membersof":
            (scope,) = self.arguments(call, 1)
            kind_name, _, scope_id = self.text(scope, f"{call.name}()").partition(":")
            if kind_name == "teamspace":
                raise PQLError("Teamspaces aren't available in this edition of Plane.")
            if kind_name != "project":
                raise PQLError('membersOf() takes "project:<uuid>".')
            project_id = self.uuid(Literal(scope_id, scope.position), f"{call.name}()")
            return list(
                ProjectMember.objects.filter(
                    workspace__slug=self.workspace_slug, project_id=project_id, is_active=True
                ).values_list("member_id", flat=True)
            )
        if kind == "cycle" and name in ("activecycle", "completedcycles", "upcomingcycles"):
            self.arguments(call, 0)
            cycles = Cycle.objects.filter(workspace__slug=self.workspace_slug)
            if name == "activecycle":
                cycles = cycles.filter(start_date__lte=self.now, end_date__gte=self.now)
            elif name == "completedcycles":
                cycles = cycles.filter(end_date__lt=self.now)
            else:
                cycles = cycles.filter(start_date__gt=self.now)
            return list(cycles.values_list("id", flat=True))
        raise PQLError(f"{call.name}() can't be used with {field}.")

    def work_item_q(self, text):
        try:
            return Q(pk=uuid.UUID(text))
        except ValueError:
            pass
        project, dash, number = text.rpartition("-")
        if dash and project and number.isdigit():
            return Q(project__identifier__iexact=project, sequence_id=int(number))
        raise PQLError(f'Expected a work item id such as "WEB-11" or a UUID, not "{text}".')

    def work_item(self, call):
        (value,) = self.arguments(call, 1)
        text = self.text(value, f"{call.name}()")
        work_item = Issue.objects.filter(workspace__slug=self.workspace_slug).filter(self.work_item_q(text)).first()
        if work_item is None:
            raise PQLError(f'There is no work item "{text}" in this workspace.')
        return work_item

    # Functions used as conditions

    def predicate(self, call):
        name = call.name.lower()
        relations = {
            "childof": self.child_of,
            "parentof": self.parent_of,
            "linkedto": self.linked_to,
            "blockedby": self.blocked_by,
            "blocks": self.blocks,
            "duplicateof": self.duplicate_of,
        }
        if name in relations:
            return relations[name](self.work_item(call))
        simple = {
            "isoverdue": lambda: Q(target_date__lt=self.today, state__group__in=OPEN_STATE_GROUPS),
            "hasnoassignee": lambda: ~linked(IssueAssignee),
            "hasnolabel": lambda: ~linked(IssueLabel),
            "istoplevel": lambda: Q(parent__isnull=True),
            "issubworkitem": lambda: Q(parent__isnull=False),
            "isepic": lambda: Q(type__is_epic=True),
            "haschildren": lambda: Q(Exists(Issue.objects.filter(parent_id=OuterRef("pk")))),
            "hasstartandduedates": lambda: Q(start_date__isnull=False, target_date__isnull=False),
            "isdraft": lambda: Q(is_draft=True),
            "isarchived": lambda: Q(archived_at__isnull=False),
            "isintake": lambda: linked(IntakeIssue, status__in=[IntakeIssueStatus.PENDING, IntakeIssueStatus.SNOOZED]),
        }
        if name in simple:
            self.arguments(call, 0)
            self.flags |= {"isdraft": {DRAFT}, "isarchived": {ARCHIVED}, "isintake": {INTAKE}}.get(name, set())
            return simple[name]()
        raise PQLError(
            f"{call.name}() can't stand alone as a condition. Compare a field with a value function, as in "
            f"dueDate < today(), or use one of {PREDICATE_NAMES}."
        )

    def child_of(self, work_item):
        return Q(parent_id=work_item.id)

    def parent_of(self, work_item):
        return Q(pk=work_item.parent_id) if work_item.parent_id else Q(pk__in=[])

    def linked_to(self, work_item):
        return Q(Exists(IssueRelation.objects.filter(issue_id=OuterRef("pk"), related_issue_id=work_item.id))) | Q(
            Exists(IssueRelation.objects.filter(issue_id=work_item.id, related_issue_id=OuterRef("pk")))
        )

    def blocked_by(self, work_item):
        # A "blocked_by" row reads: issue is blocked by related_issue.
        return Q(
            Exists(
                IssueRelation.objects.filter(
                    relation_type="blocked_by", issue_id=OuterRef("pk"), related_issue_id=work_item.id
                )
            )
        )

    def blocks(self, work_item):
        return Q(
            Exists(
                IssueRelation.objects.filter(
                    relation_type="blocked_by", issue_id=work_item.id, related_issue_id=OuterRef("pk")
                )
            )
        )

    def duplicate_of(self, work_item):
        duplicates = IssueRelation.objects.filter(relation_type="duplicate")
        return Q(Exists(duplicates.filter(issue_id=OuterRef("pk"), related_issue_id=work_item.id))) | Q(
            Exists(duplicates.filter(issue_id=work_item.id, related_issue_id=OuterRef("pk")))
        )


def build_filter(text, *, user, workspace_slug, now=None):
    """Returns (filter, flags): the Q for a PQL query, and which of isArchived, isDraft and isIntake it mentions."""
    builder = FilterBuilder(user=user, workspace_slug=workspace_slug, now=now)
    return builder.build(text), builder.flags
