# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Activity trackers for fields Plane's activity task doesn't track. plane/bgtasks/issue_activities_task.py lists them
in its ISSUE_ACTIVITY_MAPPER, next to its own trackers, and calls them with the same arguments."""

from plane.db.models import IssueActivity, IssueType
from plane.utils.uuid import is_valid_uuid


def track_type(
    requested_data,
    current_instance,
    issue_id,
    project_id,
    workspace_id,
    actor_id,
    issue_activities,
    epoch,
):
    """A change of work item type, from the app (type_id) or the v1 API (type_id or type). Recorded as field "type",
    with the type names as values and their ids as identifiers, as a state change is."""
    current_type_id = current_instance.get("type_id") or current_instance.get("type")
    requested_type_id = requested_data.get("type_id") if "type_id" in requested_data else requested_data.get("type")

    current_type_id = str(current_type_id) if current_type_id and is_valid_uuid(str(current_type_id)) else None
    requested_type_id = str(requested_type_id) if requested_type_id and is_valid_uuid(str(requested_type_id)) else None
    if current_type_id == requested_type_id:
        return
    # A request naming both type_id and type calls this twice; record the change once.
    if any(activity.field == "type" and str(activity.issue_id) == str(issue_id) for activity in issue_activities):
        return

    # all_objects: a type deleted since still has a name worth showing.
    names = {
        str(type_id): name
        for type_id, name in IssueType.all_objects.filter(
            pk__in=[value for value in (current_type_id, requested_type_id) if value]
        ).values_list("id", "name")
    }
    old_name = names.get(current_type_id) if current_type_id else None
    new_name = names.get(requested_type_id) if requested_type_id else None
    issue_activities.append(
        IssueActivity(
            issue_id=issue_id,
            actor_id=actor_id,
            verb="updated",
            old_value=old_name,
            new_value=new_name,
            field="type",
            project_id=project_id,
            workspace_id=workspace_id,
            comment="updated the work item type to",
            old_identifier=current_type_id,
            new_identifier=requested_type_id,
            epoch=epoch,
        )
    )
