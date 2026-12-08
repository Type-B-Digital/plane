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
- An epic's work items are its children (Issue.parent). An epic can't be another epic's child, and an epic's
  children aren't epics.
- An epic's progress counts its children (not grandchildren) by state group, plus the overdue ones, in the shape of
  the web app's TEpicAnalytics.
"""

# Django imports
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

# Module imports
from plane.db.models import Issue, IssueType, Project
from plane.db.models.issue_type import ProjectIssueType

EPIC_TYPE_NAME = "Epic"
# A white "Epic" icon on a violet square, as the web app's Logo component draws it.
EPIC_LOGO = {"in_use": "icon", "icon": {"name": "Epic", "color": "#ffffff", "background_color": "#7c3aed"}}

EPICS_OFF = (
    "Epics are off in this project. A project admin can turn them on in the project's settings, under Work item types."
)
NOT_AN_EPIC = "This work item isn't an epic."
EPIC_CANT_BE_CHILD = "An epic can't be a child of another work item."
OPEN_STATE_GROUPS = ("backlog", "unstarted", "started")
STATE_GROUPS = ("backlog", "unstarted", "started", "completed", "cancelled")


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


def progress(epic_ids):
    """Each epic's children by state group, and the overdue ones: {epic_id: TEpicAnalytics}."""
    today = timezone.localdate()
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


def release_work_items(epic_id):
    """Takes the epic's work items out of it (their parent becomes none), before the epic is deleted."""
    Issue.all_objects.filter(parent_id=epic_id).update(parent=None, updated_at=timezone.now())
