# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Work logs (time tracking): the rules on who sees and changes them, and their serializers. Shared by the v1 API
(plane/typeb/api/worklogs.py), the web app's endpoints (plane/typeb/app/worklogs.py) and the CSV export
(plane/typeb/tasks.py).

The rules:
- Work logs exist only where the project has time tracking on (Project.is_time_tracking_enabled). With it off, every
  endpoint refuses with TIME_TRACKING_OFF, and exports leave the project out.
- Anyone in the project who may see a work item sees all of its logs. A guest limited to their own work items sees
  only the logs on those.
- Project admins and members log time, always as themselves. Guests can't.
- People change and delete only their own logs; project admins change and delete anyone's.
"""

# Python imports
from datetime import timedelta
from datetime import timezone as dt_timezone
from decimal import ROUND_HALF_UP, Decimal

# Django imports
from django.db.models import Q, Sum
from django.utils import timezone

# Third party imports
from rest_framework import serializers

# Module imports
from plane.app.permissions import ROLE
from plane.db.models import Issue, ProjectMember
from plane.typeb.models import WORK_LOG_MAX_MINUTES, WorkLog

TIME_TRACKING_OFF = (
    "Time tracking is not enabled for this project. A project admin can turn it on in the project's settings, under "
    "Features."
)
GUESTS_CANNOT_LOG = "Guests can't log time. Ask a project admin to make you a member."
ONLY_OWN_LOGS = "You can only change your own work logs. Project admins can change anyone's."


def project_role(user, slug, project_id):
    """The user's role in the project (ROLE values), or None if they aren't an active member."""
    return (
        ProjectMember.objects.filter(workspace__slug=slug, project_id=project_id, member=user, is_active=True)
        .values_list("role", flat=True)
        .first()
    )


def can_log_time(role):
    return role in (ROLE.ADMIN.value, ROLE.MEMBER.value)


def can_change(user, role, work_log):
    """Project admins change any log; members only their own; guests none."""
    if role == ROLE.ADMIN.value:
        return True
    return can_log_time(role) and work_log.logged_by_id == user.id


def visible_work_items(user, slug, project_id, role):
    """The project's work items whose logs the user may see. A guest on a project without "guests see everything" sees
    only the work items they created, as in the rest of the app."""
    work_items = Issue.objects.filter(workspace__slug=slug, project_id=project_id)
    if role == ROLE.GUEST.value:
        work_items = work_items.filter(Q(project__guest_view_all_features=True) | Q(created_by=user))
    return work_items


def visible_work_logs(user, slug, project_id, role):
    return WorkLog.objects.filter(
        workspace__slug=slug,
        project_id=project_id,
        issue_id__in=visible_work_items(user, slug, project_id, role).values("id"),
    )


def logged_between(queryset, params):
    """Narrows logs to the days in logged_at__gte and logged_at__lte (YYYY-MM-DD, both optional), as in Plane's v2
    work log filters. Raises ValidationError on a malformed date."""
    days = DayRangeSerializer(data=params)
    days.is_valid(raise_exception=True)
    if days.validated_data.get("logged_at__gte"):
        queryset = queryset.filter(logged_at__gte=days.validated_data["logged_at__gte"])
    if days.validated_data.get("logged_at__lte"):
        queryset = queryset.filter(logged_at__lte=days.validated_data["logged_at__lte"])
    return queryset


def totals_by_work_item(work_logs):
    """[{issue_id, duration}] with each work item's total minutes, the shape of Plane's v1 total-worklogs."""
    return [
        {"issue_id": str(row["issue_id"]), "duration": row["duration"]}
        for row in work_logs.values("issue_id").annotate(duration=Sum("duration")).order_by("-duration", "issue_id")
    ]


def latest_day():
    """The latest date it is anywhere on Earth (UTC+14). A person's browser and their profile's time zone can disagree
    about what day it is, so "today" for them can be later than the server's today in their profile's zone."""
    return (timezone.now().astimezone(dt_timezone.utc) + timedelta(hours=14)).date()


def hours(minutes):
    """Minutes as hours with two decimals, as a string, for spreadsheets."""
    return str((Decimal(minutes) / 60).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


class DayRangeSerializer(serializers.Serializer):
    logged_at__gte = serializers.DateField(required=False)
    logged_at__lte = serializers.DateField(required=False)

    def validate(self, attrs):
        start, end = attrs.get("logged_at__gte"), attrs.get("logged_at__lte")
        if start and end and start > end:
            raise serializers.ValidationError("logged_at__gte must be on or before logged_at__lte.")
        return attrs


class WorkLogSerializer(serializers.ModelSerializer):
    """A work log in the shape of Plane's v1 work log API, plus issue_id and logged_at."""

    project_id = serializers.UUIDField(read_only=True)
    workspace_id = serializers.UUIDField(read_only=True)
    issue_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = WorkLog
        fields = [
            "id",
            "duration",
            "description",
            "logged_at",
            "logged_by",
            "issue_id",
            "project_id",
            "workspace_id",
            "created_at",
            "updated_at",
            "created_by",
            "updated_by",
        ]
        read_only_fields = fields


class WorkLogWriteSerializer(serializers.ModelSerializer):
    """What a caller sets: duration in minutes, description, and logged_at, the day worked (today by default).

    Plane's v1 docs also list created_by and updated_by; they're ignored, as a log is always the caller's own.
    """

    duration = serializers.IntegerField(
        min_value=1,
        max_value=WORK_LOG_MAX_MINUTES,
        help_text=f"Minutes worked, 1 to {WORK_LOG_MAX_MINUTES} (a week).",
    )
    description = serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=10000)
    logged_at = serializers.DateField(
        required=False,
        help_text="The day worked, YYYY-MM-DD; today by default. Can't be a day that hasn't begun anywhere yet.",
    )

    class Meta:
        model = WorkLog
        fields = ["duration", "description", "logged_at"]

    def validate_description(self, value):
        return (value or "").strip()

    def validate_logged_at(self, value):
        # Not timezone.localdate(): that's today in the profile's time zone, which can be a day behind the person's
        # own clock (a profile left on UTC, used from UTC+5:30, just after midnight).
        if value > latest_day():
            raise serializers.ValidationError("Work can't be logged for a day that hasn't happened yet.")
        return value


class WorkLogExportSerializer(serializers.ModelSerializer):
    """One row of the timesheet export. Column names come from the field names (CSVFormatter title-cases them)."""

    date = serializers.DateField(source="logged_at")
    project = serializers.CharField(source="issue.project.identifier")
    project_name = serializers.CharField(source="issue.project.name")
    work_item = serializers.SerializerMethodField()
    work_item_name = serializers.CharField(source="issue.name")
    member = serializers.CharField(source="logged_by.display_name")
    member_email = serializers.CharField(source="logged_by.email")
    minutes = serializers.IntegerField(source="duration")
    hours = serializers.SerializerMethodField()
    logged_on = serializers.DateTimeField(source="created_at")

    class Meta:
        model = WorkLog
        fields = [
            "date",
            "project",
            "project_name",
            "work_item",
            "work_item_name",
            "member",
            "member_email",
            "minutes",
            "hours",
            "description",
            "logged_on",
        ]
        read_only_fields = fields

    def get_work_item(self, work_log) -> str:
        return f"{work_log.issue.project.identifier}-{work_log.issue.sequence_id}"

    def get_hours(self, work_log) -> str:
        return hours(work_log.duration)
