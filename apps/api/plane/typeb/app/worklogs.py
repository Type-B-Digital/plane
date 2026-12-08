# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Work logs for the web app, which signs in with its session rather than an API key.

The work log endpoints are the v1 ones (plane/typeb/api/worklogs.py) behind session sign-in, so the app and the API
follow the same rules. Two more are for the app only: a project's summary, and the timesheet export.
"""

# Django imports
from django.db.models import Count, Sum

# Third party imports
from rest_framework import serializers, status
from rest_framework.response import Response

# Module imports
from plane.app.permissions import ROLE, allow_permission
from plane.app.serializers import ExporterHistorySerializer
from plane.app.views.base import BaseAPIView
from plane.db.models import ExporterHistory, Project, Workspace
from plane.typeb.api import worklogs as v1
from plane.typeb.api.views import error
from plane.typeb.tasks import worklog_export_task
from plane.typeb.worklogs import DayRangeSerializer, logged_between, visible_work_logs

WORK_LOG_EXPORT = "issue_worklogs"
EXPORT_FORMATS = ("csv", "xlsx", "json")
# Exports the app lists: the most recent ones are all anyone looks for.
RECENT_EXPORTS = 10


class WorkLogListCreateEndpoint(v1.WorkLogListCreate, BaseAPIView):
    pass


class WorkLogDetailEndpoint(v1.WorkLogDetail, BaseAPIView):
    pass


class ProjectWorkLogSummaryEndpoint(v1.WorkLogEndpointMixin, BaseAPIView):
    """The project's logged time: in all, per work item and per member, optionally for a range of days."""

    def get(self, request, slug, project_id):
        if refused := self.refusal():
            return refused
        work_logs = logged_between(visible_work_logs(request.user, slug, project_id, self.role), request.GET)
        totals = work_logs.aggregate(duration=Sum("duration"), entries=Count("id"))
        work_items = (
            work_logs.values("issue_id", "issue__name", "issue__sequence_id")
            .annotate(duration=Sum("duration"), entries=Count("id"))
            .order_by("-duration", "issue__sequence_id")
        )
        members = (
            work_logs.values("logged_by_id")
            .annotate(duration=Sum("duration"), entries=Count("id"))
            .order_by("-duration", "logged_by_id")
        )
        return Response(
            {
                "duration": totals["duration"] or 0,
                "entries": totals["entries"],
                "work_items": [
                    {
                        "issue_id": str(row["issue_id"]),
                        "name": row["issue__name"],
                        "sequence_id": row["issue__sequence_id"],
                        "duration": row["duration"],
                        "entries": row["entries"],
                    }
                    for row in work_items
                ],
                "members": [
                    {"member_id": str(row["logged_by_id"]), "duration": row["duration"], "entries": row["entries"]}
                    for row in members
                ],
            }
        )


class WorkLogExportRequestSerializer(DayRangeSerializer):
    provider = serializers.ChoiceField(choices=EXPORT_FORMATS, default="csv")
    project = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)


def exportable_projects(user, slug):
    """Projects whose logs the user may export: the ones they're in that have time tracking on."""
    return Project.objects.filter(
        workspace__slug=slug,
        archived_at__isnull=True,
        is_time_tracking_enabled=True,
        project_projectmember__member=user,
        project_projectmember__is_active=True,
        project_projectmember__deleted_at__isnull=True,
    ).distinct()


class WorkLogExportEndpoint(BaseAPIView):
    """Timesheet exports, through Plane's exporter: an ExporterHistory of type issue_worklogs, made into a zip in the
    background and downloaded from its url once its status is completed. Rows are the logs the person could see in the
    app, so a guest limited to their own work items gets only theirs."""

    @allow_permission(allowed_roles=[ROLE.ADMIN, ROLE.MEMBER], level="WORKSPACE")
    def post(self, request, slug):
        serializer = WorkLogExportRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        data = serializer.validated_data

        projects = exportable_projects(request.user, slug)
        if data["project"]:
            projects = projects.filter(pk__in=data["project"])
        project_ids = [str(project_id) for project_id in projects.values_list("id", flat=True)]
        if not project_ids:
            return error(
                "None of these projects has time tracking on, or you aren't in them.", status.HTTP_400_BAD_REQUEST
            )

        filters = {key: data[key].isoformat() for key in ("logged_at__gte", "logged_at__lte") if data.get(key)}
        exporter = ExporterHistory.objects.create(
            workspace=Workspace.objects.get(slug=slug),
            project=project_ids,
            initiated_by=request.user,
            provider=data["provider"],
            type=WORK_LOG_EXPORT,
            name="Worklogs",
            filters=filters,
        )
        worklog_export_task.delay(token_id=exporter.token)
        return Response(ExporterHistorySerializer(exporter).data, status=status.HTTP_201_CREATED)

    @allow_permission(allowed_roles=[ROLE.ADMIN, ROLE.MEMBER], level="WORKSPACE")
    def get(self, request, slug):
        """The person's own recent timesheet exports, newest first."""
        exports = ExporterHistory.objects.filter(
            workspace__slug=slug, type=WORK_LOG_EXPORT, initiated_by=request.user
        ).select_related("initiated_by")[:RECENT_EXPORTS]
        return Response(ExporterHistorySerializer(exports, many=True).data)
