# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Bulk operations on work items, for the web app's list, spreadsheet and timeline layouts.

The web app selects work items and calls two endpoints that Plane serves only in its paid edition:

- ``POST .../bulk-operation-issues/`` with ``{"issue_ids": [...], "properties": {...}}`` changes properties of many
  work items. State, work item type, priority, start and due dates, estimate and cycle replace the current value (null
  clears it, except for state and type); labels, assignees and modules are added to the ones already set. That is how
  the web app's store applies the same change on its side (``bulkUpdateProperties``).
- ``POST .../bulk-subscribe-issues/`` with ``{"issue_ids": [...]}`` subscribes the caller to many work items.

Each change follows the single edit it stands for (``IssueViewSet.partial_update``, the cycle and module work item
endpoints, and ``subscribe``): the same people may make it, the same values are valid, and it records the same
activity through ``issue_activity``. The activity feed, notifications and webhooks then read as if each work item had
been edited on its own. A request is all or nothing: if a work item or a value isn't valid, nothing changes, and the
answer names what was wrong.
"""

# Python imports
import json
from datetime import date
from functools import partial
from uuid import UUID

# Django imports
from django.core import serializers
from django.db import transaction
from django.utils import timezone

# Third party imports
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

# Module imports
from plane.app.permissions import ROLE
from plane.app.views.base import BaseAPIView
from plane.bgtasks.issue_activities_task import issue_activity
from plane.bgtasks.webhook_task import model_activity
from plane.db.models import (
    Cycle,
    CycleIssue,
    EstimatePoint,
    Issue,
    IssueAssignee,
    IssueLabel,
    IssueSubscriber,
    IssueType,
    Label,
    Module,
    ModuleIssue,
    Project,
    ProjectMember,
    State,
    WorkspaceMember,
)
from plane.typeb.work_item_types import check_work_item_type
from plane.utils.error_codes import ERROR_CODES
from plane.utils.host import base_host

# The most work items one request may name. The web app sends the ones selected on screen.
MAX_WORK_ITEMS = 1000

# Properties stored on the work item itself. They replace the current value.
ISSUE_FIELDS = ("state_id", "type_id", "priority", "start_date", "target_date", "estimate_point")
# The model field each of them sets.
MODEL_FIELDS = {
    "state_id": "state",
    "type_id": "type",
    "priority": "priority",
    "start_date": "start_date",
    "target_date": "target_date",
    "estimate_point": "estimate_point",
}
# Properties added to the values already set.
ADDED_FIELDS = ("label_ids", "assignee_ids")
PROPERTIES = {*ISSUE_FIELDS, *ADDED_FIELDS, "cycle_id", "module_ids"}
# Plane's cycle and module work item endpoints admit project admins and members only: a guest may not change the cycle
# or modules even of a work item they created.
PLANNING_FIELDS = {"cycle_id", "module_ids"}
PRIORITIES = {value for value, _ in Issue.PRIORITY_CHOICES}

FORBIDDEN = {"error": "You don't have the required permissions."}

# Which work items of a project a caller may edit: every one, or only those they created.
EVERY, OWN = "every", "own"


class BulkError(Exception):
    """A request refused as a whole, with the answer to send."""

    def __init__(self, body, status_code=status.HTTP_400_BAD_REQUEST):
        super().__init__(body)
        self.body = body
        self.status_code = status_code


def edit_scope(user, slug, project_id):
    """Which work items ``user`` may edit, as ``allow_permission`` decides it for a single edit
    (``IssueViewSet.partial_update``): project admins and members, and workspace admins in the project, may edit every
    work item; anyone else in the project and the workspace (a guest) may edit the ones they created. Returns EVERY, OWN
    or None."""
    project_role = (
        ProjectMember.objects.filter(member=user, workspace__slug=slug, project_id=project_id, is_active=True)
        .values_list("role", flat=True)
        .first()
    )
    if project_role is None:
        return None
    if project_role in (ROLE.ADMIN.value, ROLE.MEMBER.value):
        return EVERY
    workspace_role = (
        WorkspaceMember.objects.filter(member=user, workspace__slug=slug, is_active=True)
        .values_list("role", flat=True)
        .first()
    )
    if workspace_role is None:
        return None
    return EVERY if workspace_role == ROLE.ADMIN.value else OWN


def parse_ids(value, name):
    """A list of one or more ids, as strings, without repeats, in the order given."""
    if not isinstance(value, list) or not value:
        raise BulkError({"error": f"{name} must be a list of one or more ids."})
    ids = []
    for item in value:
        try:
            ids.append(str(UUID(str(item))))
        except ValueError:
            raise BulkError({"error": f"{name} has a value that isn't an id: {item}"}) from None
    return list(dict.fromkeys(ids))


def parse_work_item_ids(value):
    ids = parse_ids(value, "issue_ids")
    if len(ids) > MAX_WORK_ITEMS:
        raise BulkError({"error": f"A bulk operation can change at most {MAX_WORK_ITEMS} work items."})
    return ids


def parse_id(value, name):
    """One id as a string, or None for null."""
    if value is None:
        return None
    try:
        return str(UUID(str(value)))
    except ValueError:
        raise BulkError({"error": f"{name} must be an id or null."}) from None


def parse_date(value, name):
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise BulkError({"error": f"{name} must be a date (YYYY-MM-DD) or null."}) from None


def require_all(ids, found, name, error):
    """``ids`` if every one of them is in ``found``, else a refusal naming the ones that aren't."""
    found = {str(value) for value in found}
    missing = [value for value in ids if value not in found]
    if missing:
        raise BulkError({"error": error, name: missing})
    return ids


def read_properties(data, project):
    """Check the requested properties against the project, with the rules of the single edits. Returns the values to
    store: a State, IssueType, EstimatePoint or Cycle (or None to clear), dates, and lists of ids as strings."""
    if not isinstance(data, dict) or not data:
        raise BulkError({"error": "properties must name at least one property to change."})
    unknown = sorted(set(data) - PROPERTIES)
    if unknown:
        raise BulkError({"error": f"These properties can't be changed in bulk: {', '.join(unknown)}."})

    values = {}
    if "state_id" in data:
        state_id = parse_id(data["state_id"], "state_id")
        # State.objects leaves out intake's triage state, as the single edit does.
        state = State.objects.filter(pk=state_id, project_id=project.id).first() if state_id else None
        if state is None:
            raise BulkError({"error": "state_id must be a state of this project."})
        values["state_id"] = state
    if "type_id" in data:
        type_id = parse_id(data["type_id"], "type_id")
        issue_type = IssueType.objects.filter(pk=type_id).first() if type_id else None
        if issue_type is None:
            raise BulkError({"error": "type_id must be a work item type of this project."})
        # The single edit's rule: an active type of the project, which must have types on.
        try:
            values["type_id"] = check_work_item_type(issue_type, project_id=project.id, allow_epic=False)
        except ValidationError as exc:
            raise BulkError({"error": str(exc.detail["type_id"][0])}) from None
    if "priority" in data:
        if data["priority"] not in PRIORITIES:
            raise BulkError({"error": f"priority must be one of: {', '.join(sorted(PRIORITIES))}."})
        values["priority"] = data["priority"]
    for name in ("start_date", "target_date"):
        if name in data:
            values[name] = parse_date(data[name], name)
    if "estimate_point" in data:
        point_id = parse_id(data["estimate_point"], "estimate_point")
        point = None
        if point_id is not None:
            if project.estimate_id is not None:
                point = EstimatePoint.objects.filter(
                    pk=point_id, project_id=project.id, estimate_id=project.estimate_id
                ).first()
            if point is None:
                raise BulkError({"error": "estimate_point must be a point of this project's estimate."})
        values["estimate_point"] = point
    if "label_ids" in data:
        ids = parse_ids(data["label_ids"], "label_ids")
        found = Label.objects.filter(project_id=project.id, pk__in=ids).values_list("id", flat=True)
        values["label_ids"] = require_all(ids, found, "label_ids", "label_ids must be labels of this project.")
    if "assignee_ids" in data:
        ids = parse_ids(data["assignee_ids"], "assignee_ids")
        # The rule of IssueCreateSerializer: active project members whose role is member or admin.
        found = ProjectMember.objects.filter(
            project_id=project.id, role__gte=ROLE.MEMBER.value, is_active=True, member_id__in=ids
        ).values_list("member_id", flat=True)
        values["assignee_ids"] = require_all(
            ids, found, "assignee_ids", "assignee_ids must be members of this project; guests can't be assigned."
        )
    if "module_ids" in data:
        ids = parse_ids(data["module_ids"], "module_ids")
        found = Module.objects.filter(project_id=project.id, pk__in=ids, archived_at__isnull=True).values_list(
            "id", flat=True
        )
        values["module_ids"] = require_all(
            ids, found, "module_ids", "module_ids must be modules of this project that aren't archived."
        )
    if "cycle_id" in data:
        cycle_id = parse_id(data["cycle_id"], "cycle_id")
        cycle = None
        if cycle_id is not None:
            cycle = Cycle.objects.filter(pk=cycle_id, project_id=project.id, archived_at__isnull=True).first()
            if cycle is None:
                raise BulkError({"error": "cycle_id must be a cycle of this project that isn't archived."})
            # The rule for adding work items to a cycle one at a time.
            if cycle.end_date is not None and cycle.end_date < timezone.now():
                raise BulkError({"error": "The cycle has already been completed, so no work items can be added to it."})
        values["cycle_id"] = cycle
    return values


def editable_issues(slug, project_id, issue_ids, user, scope):
    """The work items to change. Like a single edit, this leaves out archived work items, work items of an archived
    project, drafts and intake's triage; a guest gets only the work items they created."""
    issues = list(Issue.issue_objects.filter(workspace__slug=slug, project_id=project_id, pk__in=issue_ids))
    found = {str(issue.id) for issue in issues}
    missing = [issue_id for issue_id in issue_ids if issue_id not in found]
    if missing:
        raise BulkError(
            {
                "error": "Some work items can't be edited: they aren't in this project, or they're archived, "
                "drafts or in intake.",
                "issue_ids": missing,
            }
        )
    if scope == OWN:
        others = [str(issue.id) for issue in issues if issue.created_by_id != user.id]
        if others:
            raise BulkError(
                {"error": "Guests can only edit the work items they created.", "issue_ids": others},
                status.HTTP_403_FORBIDDEN,
            )
    return issues


def check_dates(issues, values):
    """Refuse dates that would put a work item's start after its due date, counting the date it keeps when only one of
    them changes."""
    if "start_date" not in values and "target_date" not in values:
        return
    invalid = []
    for issue in issues:
        start = values["start_date"] if "start_date" in values else issue.start_date
        target = values["target_date"] if "target_date" in values else issue.target_date
        if start is not None and target is not None and start > target:
            invalid.append(str(issue.id))
    if invalid:
        # The web app has a message for each code: the start date set is after a due date, or the due date set is
        # before a start date. Setting both says only that they don't fit.
        if "target_date" not in values:
            error = "INVALID_ISSUE_START_DATE"
        elif "start_date" not in values:
            error = "INVALID_ISSUE_TARGET_DATE"
        else:
            error = "INVALID_ISSUE_DATES"
        raise BulkError(
            {
                "error_code": ERROR_CODES[error],
                "error_message": error,
                "error": "The start date can't be after the due date.",
                "issue_ids": invalid,
            }
        )


def as_json(value):
    """A value as the activity task and webhooks expect it, like the single edit's serializer gives it: ids and dates
    as strings."""
    if value is None:
        return None
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (State, EstimatePoint, IssueType)):
        return str(value.pk)
    return str(value)


def stored_value(issue, name):
    attname = "estimate_point_id" if name == "estimate_point" else name
    return as_json(getattr(issue, attname))


class BulkUpdate:
    """Applies checked properties to work items in one transaction, and queues, for after it commits, the activity
    and webhooks each single edit would have sent."""

    def __init__(self, request, slug, project, issues, values):
        self.actor_id = str(request.user.id)
        self.slug = slug
        self.project = project
        self.issues = issues
        self.values = values
        self.origin = base_host(request=request, is_app=True)
        self.epoch = int(timezone.now().timestamp())
        # Audit fields for the rows we create.
        self.row = {
            "project_id": project.id,
            "workspace_id": project.workspace_id,
            "created_by_id": request.user.id,
            "updated_by_id": request.user.id,
        }

    def run(self):
        with transaction.atomic():
            self.update_issues()
            if "cycle_id" in self.values:
                self.update_cycle()
            if "module_ids" in self.values:
                self.add_modules()

    def activity(self, **kwargs):
        transaction.on_commit(
            partial(
                issue_activity.delay,
                actor_id=self.actor_id,
                project_id=str(self.project.id),
                epoch=self.epoch,
                notification=True,
                origin=self.origin,
                **kwargs,
            ),
            robust=True,
        )

    def linked_ids(self, model, field):
        """The ids each work item links to through ``model`` (labels or assignees), as strings."""
        linked = {issue.id: [] for issue in self.issues}
        for issue_id, linked_id in model.objects.filter(issue__in=self.issues).values_list("issue_id", field):
            linked[issue_id].append(str(linked_id))
        return linked

    def update_issues(self):
        fields = [name for name in ISSUE_FIELDS if name in self.values]
        added = [name for name in ADDED_FIELDS if name in self.values]
        if not fields and not added:
            return
        linked = {
            "label_ids": self.linked_ids(IssueLabel, "label_id") if "label_ids" in added else {},
            "assignee_ids": self.linked_ids(IssueAssignee, "assignee_id") if "assignee_ids" in added else {},
        }
        new_rows = {"label_ids": [], "assignee_ids": []}
        now = timezone.now()

        for issue in self.issues:
            # The changed properties before and after, as the single edit sends them to the activity task.
            before, after = {}, {}
            for name in fields:
                old, new = stored_value(issue, name), as_json(self.values[name])
                if old != new:
                    before[name], after[name] = old, new
            changed = list(before)
            for name in added:
                current = linked[name][issue.id]
                missing = [value for value in self.values[name] if value not in current]
                if missing:
                    # The activity task records the ids in after but not in before as added.
                    before[name], after[name] = current, current + missing
                    if name == "label_ids":
                        new_rows[name] += [IssueLabel(issue=issue, label_id=value, **self.row) for value in missing]
                    else:
                        new_rows[name] += [
                            IssueAssignee(issue=issue, assignee_id=value, **self.row) for value in missing
                        ]
            if not before:
                continue

            if changed:
                for name in changed:
                    setattr(issue, MODEL_FIELDS[name], self.values[name])
                issue.updated_at = now
                issue.updated_by_id = self.actor_id
                # Save only what changed, so a concurrent edit to another field isn't overwritten. Issue.save() adds
                # completed_at when the state changes.
                issue.save(
                    update_fields=[*(MODEL_FIELDS[name] for name in changed), "updated_at", "updated_by"],
                    disable_auto_set_user=True,
                )

            self.activity(
                type="issue.activity.updated",
                issue_id=str(issue.id),
                requested_data=json.dumps(after),
                current_instance=json.dumps(before),
            )
            transaction.on_commit(
                partial(
                    model_activity.delay,
                    model_name="issue",
                    model_id=str(issue.id),
                    requested_data=after,
                    current_instance=json.dumps(before),
                    actor_id=self.actor_id,
                    slug=self.slug,
                    origin=self.origin,
                ),
                robust=True,
            )

        IssueLabel.objects.bulk_create(new_rows["label_ids"], batch_size=100, ignore_conflicts=True)
        IssueAssignee.objects.bulk_create(new_rows["assignee_ids"], batch_size=100, ignore_conflicts=True)

    def update_cycle(self):
        """Move the work items to the cycle, or take them out of their cycle for null, as CycleIssueViewSet's create
        and destroy do, with the same activity."""
        cycle = self.values["cycle_id"]
        rows = list(CycleIssue.objects.filter(issue__in=self.issues, project_id=self.project.id))

        if cycle is None:
            for row in rows:
                self.activity(
                    type="cycle.activity.deleted",
                    issue_id=str(row.issue_id),
                    requested_data=json.dumps({"cycle_id": str(row.cycle_id), "issues": [str(row.issue_id)]}),
                    current_instance=None,
                )
            CycleIssue.objects.filter(pk__in=[row.pk for row in rows]).delete()
            return

        # Work items already in the cycle stay as they are; any other cycle row a work item has moves to the cycle.
        handled = {row.issue_id for row in rows if row.cycle_id == cycle.id}
        moved, moved_records = [], []
        now = timezone.now()
        for row in rows:
            if row.issue_id in handled:
                continue
            handled.add(row.issue_id)
            moved_records.append(
                {"old_cycle_id": str(row.cycle_id), "new_cycle_id": str(cycle.id), "issue_id": str(row.issue_id)}
            )
            row.cycle_id = cycle.id
            row.updated_at = now
            row.updated_by_id = self.actor_id
            moved.append(row)
        CycleIssue.objects.bulk_update(moved, ["cycle_id", "updated_at", "updated_by"], batch_size=100)
        created = CycleIssue.objects.bulk_create(
            [
                CycleIssue(cycle_id=cycle.id, issue_id=issue.id, **self.row)
                for issue in self.issues
                if issue.id not in handled
            ],
            batch_size=100,
        )
        if moved_records or created:
            self.activity(
                type="cycle.activity.created",
                issue_id=None,
                requested_data=json.dumps({"cycles_list": [str(issue.id) for issue in self.issues]}),
                current_instance=json.dumps(
                    {
                        "updated_cycle_issues": moved_records,
                        "created_cycle_issues": serializers.serialize("json", created),
                    }
                ),
            )

    def add_modules(self):
        """Add the work items to the modules, as ModuleIssueViewSet's create_issue_modules does, with the same
        activity; links that already exist are left alone."""
        module_ids = self.values["module_ids"]
        existing = set(
            ModuleIssue.objects.filter(issue__in=self.issues, module_id__in=module_ids).values_list(
                "issue_id", "module_id"
            )
        )
        rows = []
        for issue in self.issues:
            for module_id in module_ids:
                if (issue.id, UUID(module_id)) in existing:
                    continue
                rows.append(ModuleIssue(issue=issue, module_id=module_id, **self.row))
                self.activity(
                    type="module.activity.created",
                    issue_id=str(issue.id),
                    requested_data=json.dumps({"module_id": module_id}),
                    current_instance=None,
                )
        ModuleIssue.objects.bulk_create(rows, batch_size=100, ignore_conflicts=True)


class BulkUpdateWorkItemsEndpoint(BaseAPIView):
    """Change properties of many work items of a project at once."""

    def post(self, request, slug, project_id):
        try:
            scope = edit_scope(request.user, slug, project_id)
            if scope is None:
                raise BulkError(FORBIDDEN, status.HTTP_403_FORBIDDEN)
            issue_ids = parse_work_item_ids(request.data.get("issue_ids"))
            properties = request.data.get("properties")
            if scope != EVERY and isinstance(properties, dict) and PLANNING_FIELDS & properties.keys():
                raise BulkError(
                    {"error": "Only project admins and members can change cycles and modules."},
                    status.HTTP_403_FORBIDDEN,
                )
            project = Project.objects.get(pk=project_id, workspace__slug=slug)
            if project.archived_at is not None:
                raise BulkError({"error": "This project is archived, so its work items can't be edited."})
            values = read_properties(properties, project)
            issues = editable_issues(slug, project_id, issue_ids, request.user, scope)
            check_dates(issues, values)
        except BulkError as error:
            return Response(error.body, status=error.status_code)

        BulkUpdate(request, slug, project, issues, values).run()
        return Response(status=status.HTTP_204_NO_CONTENT)


class BulkSubscribeWorkItemsEndpoint(BaseAPIView):
    """Subscribe the caller to many work items of a project. Anyone in the project may, as with ``subscribe`` for one
    work item; a guest who sees only the work items they created may subscribe only to those. Work items the caller
    already follows are left as they are."""

    def post(self, request, slug, project_id):
        membership = ProjectMember.objects.filter(
            member=request.user, workspace__slug=slug, project_id=project_id, is_active=True
        ).first()
        if membership is None:
            return Response(FORBIDDEN, status=status.HTTP_403_FORBIDDEN)
        try:
            issue_ids = parse_work_item_ids(request.data.get("issue_ids"))
        except BulkError as error:
            return Response(error.body, status=error.status_code)

        project = Project.objects.get(pk=project_id, workspace__slug=slug)
        # subscribe() takes any work item of the project, archived ones included.
        issues = list(Issue.objects.filter(workspace__slug=slug, project_id=project_id, pk__in=issue_ids))
        found = {str(issue.id) for issue in issues}
        missing = [issue_id for issue_id in issue_ids if issue_id not in found]
        if missing:
            return Response(
                {"error": "Some work items aren't in this project.", "issue_ids": missing},
                status=status.HTTP_400_BAD_REQUEST,
            )
        # The rule of issue_hidden_from_guest: a guest sees only their own work items unless the project lets guests
        # see everything.
        if membership.role == ROLE.GUEST.value and not project.guest_view_all_features:
            hidden = [str(issue.id) for issue in issues if issue.created_by_id != request.user.id]
            if hidden:
                return Response(
                    {"error": "Guests can only follow the work items they created.", "issue_ids": hidden},
                    status=status.HTTP_403_FORBIDDEN,
                )

        subscribed = set(
            IssueSubscriber.objects.filter(issue__in=issues, subscriber=request.user).values_list("issue_id", flat=True)
        )
        new = [issue for issue in issues if issue.id not in subscribed]
        IssueSubscriber.objects.bulk_create(
            [
                IssueSubscriber(
                    issue=issue,
                    subscriber=request.user,
                    project_id=project.id,
                    workspace_id=project.workspace_id,
                    created_by=request.user,
                    updated_by=request.user,
                )
                for issue in new
            ],
            batch_size=100,
            ignore_conflicts=True,
        )
        return Response({"subscribed": len(new), "already_subscribed": len(subscribed)}, status=status.HTTP_200_OK)
