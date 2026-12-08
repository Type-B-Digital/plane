# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Epics: work items whose type is the project's epic type (IssueType.is_epic). Shared by the web app's epic endpoints
(plane/typeb/app/epics.py), the v1 API (plane/typeb/api/epics.py and work_item_types.py) and the work item type check.

The rules:

- A project has epics on when it has an active epic type. Turning epics on makes that type ("Epic", with the epic
  icon) and links it to the project, or reactivates it; turning them off deactivates it, and the project's epics stay
  as they are. Epics don't need work item types to be on.
- The epic type's name stays "Epic", the name Plane's MCP server looks for (`workitem_type resolve name=Epic`).
- Only a work item type that is the epic type is named "Epic" (ignoring case), so `resolve` finds one type.
- An epic's work items are its children (Issue.parent). An epic has no parent, so it is nobody's child, on every path
  that sets a parent (the work item serializers, sub-work items, search).
- Deleting an epic, by any route, keeps its work items: they lose their parent (signals.py; the bulk delete calls
  release_work_items_of_epics). Plane's soft delete would otherwise delete them with it, as Issue.parent cascades.
- An epic's progress counts its children (not grandchildren) by state group, plus the overdue ones by the user's date,
  in the shape of the web app's TEpicAnalytics.
"""

# Python imports
from zoneinfo import ZoneInfo

# Django imports
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

# Third party imports
from rest_framework import serializers

# Module imports
from plane.db.models import Issue, IssueActivity, IssueType, Project
from plane.db.models.issue_type import ProjectIssueType

EPIC_TYPE_NAME = "Epic"
# A white "Epic" icon on a violet square, as the web app's Logo component draws it.
EPIC_LOGO = {"in_use": "icon", "icon": {"name": "Epic", "color": "#ffffff", "background_color": "#7c3aed"}}

EPICS_OFF = (
    "Epics are off in this project. A project admin can turn them on in the project's settings, under Work item types."
)
NOT_AN_EPIC = "This work item isn't an epic."
EPIC_CANT_BE_CHILD = "An epic can't be a child of another work item."
EPIC_NAME_IN_USE = (
    'This project has a work item type named "Epic". Rename it, then turn epics on: the name is kept for the epic type.'
)
EPIC_NAME_RESERVED = (
    "The name \"Epic\" is kept for the project's epic type. Turn epics on in the project's settings to get it, or pick "
    "another name."
)
OPEN_STATE_GROUPS = ("backlog", "unstarted", "started")
STATE_GROUPS = ("backlog", "unstarted", "started", "completed", "cancelled")


class EpicNameInUse(Exception):
    """Epics can't be turned on while another type of the project is named "Epic" (callers answer 409)."""


def epic_type(project_id, *, active_only=False):
    """The project's epic type, or None."""
    types = IssueType.objects.filter(
        is_epic=True,
        project_issue_types__project_id=project_id,
        project_issue_types__deleted_at__isnull=True,
    )
    if active_only:
        types = types.filter(is_active=True)
    return types.order_by("created_at").first()


def epics_enabled(project_id):
    return epic_type(project_id, active_only=True) is not None


@transaction.atomic
def enable_epics(project_id):
    """Turns epics on for the project: makes its epic type or reactivates it. Returns the type."""
    project = Project.objects.select_for_update().get(pk=project_id)
    issue_type = epic_type(project.id)
    if issue_type is None:
        # A type named "Epic" from before epics (the name is kept for the epic type now) would answer `resolve`.
        named_epic = IssueType.objects.filter(
            is_epic=False,
            name__iexact=EPIC_TYPE_NAME,
            project_issue_types__project_id=project.id,
            project_issue_types__deleted_at__isnull=True,
        )
        if named_epic.exists():
            raise EpicNameInUse(EPIC_NAME_IN_USE)
        issue_type = IssueType.objects.create(
            workspace_id=project.workspace_id,
            name=EPIC_TYPE_NAME,
            logo_props=EPIC_LOGO,
            is_epic=True,
            is_active=True,
        )
        ProjectIssueType.objects.create(project=project, workspace_id=project.workspace_id, issue_type=issue_type)
    elif not issue_type.is_active:
        issue_type.is_active = True
        issue_type.save(update_fields=["is_active", "updated_at"])
    return issue_type


def disable_epics(project_id):
    """Turns epics off: the epic type stops being usable; the project's epics keep it."""
    issue_type = epic_type(project_id, active_only=True)
    if issue_type is not None:
        issue_type.is_active = False
        issue_type.save(update_fields=["is_active", "updated_at"])
    return issue_type


def is_epic(work_item):
    return bool(work_item.type_id) and IssueType.all_objects.filter(pk=work_item.type_id, is_epic=True).exists()


def epic_queryset(manager=None):
    """Work items that are epics (of any project), from `manager` (Issue.issue_objects by default)."""
    return (manager or Issue.issue_objects).filter(type__is_epic=True)


def user_today(user):
    """Today's date where the user is (their profile's time zone), as the web app counts overdue work items."""
    try:
        zone = ZoneInfo(getattr(user, "user_timezone", None) or "UTC")
    except (KeyError, ValueError):
        zone = ZoneInfo("UTC")
    return timezone.now().astimezone(zone).date()


def progress(epic_ids, *, today=None):
    """Each epic's children by state group, and the overdue ones (target date before `today`, the server's date when
    none is given): {epic_id: TEpicAnalytics}."""
    today = today or timezone.localdate()
    empty = {**{f"{group}_issues": 0 for group in STATE_GROUPS}, "overdue_issues": 0}
    counts = {str(epic_id): dict(empty) for epic_id in epic_ids}
    rows = (
        Issue.issue_objects.filter(parent_id__in=epic_ids)
        .values("parent_id", "state__group")
        .annotate(
            total=Count("id"),
            overdue=Count("id", filter=Q(target_date__lt=today, state__group__in=OPEN_STATE_GROUPS)),
        )
    )
    for row in rows:
        epic = counts[str(row["parent_id"])]
        group = row["state__group"]
        if group in STATE_GROUPS:
            epic[f"{group}_issues"] += row["total"]
        epic["overdue_issues"] += row["overdue"]
    return counts


def release_work_items(epic, *, actor_id=None):
    """Takes the epic's work items out of it (their parent becomes none) as the epic is deleted, and records that in
    each one's activity, as Plane's own parent change does. Deleted work items are left alone. Returns how many."""
    children = list(
        Issue.all_objects.filter(parent_id=epic.id, deleted_at__isnull=True).values_list(
            "id", "project_id", "workspace_id"
        )
    )
    if not children:
        return 0
    Issue.all_objects.filter(pk__in=[child[0] for child in children]).update(parent=None, updated_at=timezone.now())
    identifier = Project.all_objects.filter(pk=epic.project_id).values_list("identifier", flat=True).first()
    epoch = int(timezone.now().timestamp())
    IssueActivity.objects.bulk_create(
        [
            IssueActivity(
                issue_id=child_id,
                project_id=project_id,
                workspace_id=workspace_id,
                actor_id=actor_id,
                verb="updated",
                field="parent",
                old_value=f"{identifier}-{epic.sequence_id}",
                new_value="",
                old_identifier=epic.id,
                new_identifier=None,
                comment="updated the parent issue to",
                epoch=epoch,
            )
            for child_id, project_id, workspace_id in children
        ]
    )
    return len(children)


def release_work_items_of_epics(work_items, *, actor_id=None):
    """release_work_items for each epic among the work items, before they're deleted in bulk."""
    for epic in Issue.all_objects.filter(pk__in=[work_item.pk for work_item in work_items], type__is_epic=True):
        release_work_items(epic, actor_id=actor_id)


# Parents


def check_epic_parent(attrs, instance=None):
    """Refuses a parent for an epic: on create, or when a change sets the parent or the type. attrs are a work item
    serializer's validated fields (the parent under "parent", the type under "type"); instance is the work item being
    changed. An epic's children aren't refused: work items join an epic by taking it as their parent."""
    if instance is not None and "parent" not in attrs and "type" not in attrs:
        return
    issue_type = attrs["type"] if "type" in attrs else getattr(instance, "type", None)
    parent = attrs["parent"] if "parent" in attrs else getattr(instance, "parent", None)
    if parent is not None and issue_type is not None and issue_type.is_epic:
        raise serializers.ValidationError({"parent_id": EPIC_CANT_BE_CHILD})


def epics_among(work_item_ids):
    """Whether any of the work items is an epic."""
    return Issue.all_objects.filter(pk__in=work_item_ids, type__is_epic=True).exists()


def parent_candidates(issues, issue_id, *, for_parent):
    """Narrows the search for a work item's parent (for_parent) or new children: an epic takes no parent, and an epic
    isn't offered as anyone's child."""
    if for_parent:
        return issues.none() if Issue.all_objects.filter(pk=issue_id, type__is_epic=True).exists() else issues
    return issues.exclude(type__is_epic=True)


def epic_children_count_as_top_level(filters):
    """For the project's work item list, which leaves epics out: with sub-work items hidden, a work item whose parent
    is an epic still gets a row. Takes `parent__isnull` out of Plane's filters and returns (filters, Q) to apply."""
    if filters.get("parent__isnull") is not True:
        return filters, Q()
    filters = {key: value for key, value in filters.items() if key != "parent__isnull"}
    return filters, Q(parent__isnull=True) | Q(parent__type__is_epic=True)
