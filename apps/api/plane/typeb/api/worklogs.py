# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Work logs in the public v1 API, at the paths and in the shapes of Plane's published v1 work log API, which the
official MCP server and SDK call:

- work-items/<id>/worklogs/: list (a plain array, newest first) and create;
- work-items/<id>/worklogs/<id>/: get, update (PATCH) and delete;
- total-worklogs/: each work item's total minutes, [{issue_id, duration}].

Durations are minutes. Who may do what is in plane/typeb/worklogs.py. The web app's endpoints (plane/typeb/app/)
reuse these views with session sign-in.
"""

# Third party imports
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.api.views.base import BaseAPIView
from plane.app.permissions import ProjectLitePermission
from plane.db.models import Project
from plane.typeb.api.views import error
from plane.typeb.models import WorkLog
from plane.typeb.worklogs import (
    GUESTS_CANNOT_LOG,
    ONLY_OWN_LOGS,
    TIME_TRACKING_OFF,
    WorkLogSerializer,
    WorkLogWriteSerializer,
    can_change,
    can_log_time,
    logged_between,
    project_role,
    totals_by_work_item,
    visible_work_items,
    visible_work_logs,
)

TAGS = ["Work Logs"]
DAY_RANGE = [
    OpenApiParameter("logged_at__gte", str, description="Only logs for this day (YYYY-MM-DD) or later."),
    OpenApiParameter("logged_at__lte", str, description="Only logs for this day (YYYY-MM-DD) or earlier."),
]
OFF_OR_INVALID = OpenApiResponse(description="Invalid input, or time tracking is off for the project.")


class WorkLogEndpointMixin:
    """The checks every work log request makes. The handlers below are mixins too: the v1 endpoints at the end of this
    file mix them into the v1 BaseAPIView, and plane/typeb/app/worklogs.py into the web app's."""

    # Any active project member; what each role may do is checked per request.
    permission_classes = [ProjectLitePermission]
    # Lets the OpenAPI generator see the model; the views build their own querysets.
    queryset = WorkLog.objects.none()

    def refusal(self):
        """A response refusing the request when the project has time tracking off, else None. Sets self.role."""
        project = Project.objects.get(workspace__slug=self.workspace_slug, pk=self.project_id, archived_at__isnull=True)
        if not project.is_time_tracking_enabled:
            return error(TIME_TRACKING_OFF, status.HTTP_400_BAD_REQUEST)
        self.role = project_role(self.request.user, self.workspace_slug, self.project_id)
        return None

    def work_item(self):
        """The work item in the URL; a 404 if it isn't in the project or the user may not see it."""
        return visible_work_items(self.request.user, self.workspace_slug, self.project_id, self.role).get(
            pk=self.kwargs["work_item_id"]
        )

    def work_logs(self, work_item):
        return WorkLog.objects.filter(issue=work_item, project_id=self.project_id)


class WorkLogListCreate(WorkLogEndpointMixin):
    @extend_schema(
        operation_id="list_work_item_work_logs",
        tags=TAGS,
        summary="List a work item's work logs",
        description="Every log on the work item, newest day first, as a plain array. Durations are minutes.",
        responses={200: WorkLogSerializer(many=True), 400: OFF_OR_INVALID},
    )
    def get(self, request, slug, project_id, work_item_id):
        if refused := self.refusal():
            return refused
        return Response(WorkLogSerializer(self.work_logs(self.work_item()), many=True).data)

    @extend_schema(
        operation_id="create_work_item_work_log",
        tags=TAGS,
        summary="Log time on a work item",
        description=(
            "Logs time as the caller. duration is minutes; logged_at is the day worked (YYYY-MM-DD, today by default). "
            "Project admins and members only."
        ),
        request=WorkLogWriteSerializer,
        responses={201: WorkLogSerializer, 400: OFF_OR_INVALID, 403: OpenApiResponse(description="A guest.")},
    )
    def post(self, request, slug, project_id, work_item_id):
        if refused := self.refusal():
            return refused
        work_item = self.work_item()
        if not can_log_time(self.role):
            return error(GUESTS_CANNOT_LOG, status.HTTP_403_FORBIDDEN)
        serializer = WorkLogWriteSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        work_log = serializer.save(issue=work_item, project_id=project_id, logged_by=request.user)
        return Response(WorkLogSerializer(work_log).data, status=status.HTTP_201_CREATED)


class WorkLogDetail(WorkLogEndpointMixin):
    def work_log(self):
        return self.work_logs(self.work_item()).get(pk=self.kwargs["pk"])

    @extend_schema(
        operation_id="retrieve_work_item_work_log",
        tags=TAGS,
        summary="Get a work log",
        responses={200: WorkLogSerializer, 400: OFF_OR_INVALID},
    )
    def get(self, request, slug, project_id, work_item_id, pk):
        if refused := self.refusal():
            return refused
        return Response(WorkLogSerializer(self.work_log()).data)

    @extend_schema(
        operation_id="update_work_item_work_log",
        tags=TAGS,
        summary="Change a work log",
        description=(
            "Sets any of duration (minutes), description and logged_at. Your own logs, or any as a project admin."
        ),
        request=WorkLogWriteSerializer,
        responses={200: WorkLogSerializer, 400: OFF_OR_INVALID, 403: OpenApiResponse(description="Not yours.")},
    )
    def patch(self, request, slug, project_id, work_item_id, pk):
        if refused := self.refusal():
            return refused
        work_log = self.work_log()
        if not can_change(request.user, self.role, work_log):
            return error(ONLY_OWN_LOGS, status.HTTP_403_FORBIDDEN)
        serializer = WorkLogWriteSerializer(work_log, data=request.data, partial=True)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        return Response(WorkLogSerializer(serializer.save()).data)

    @extend_schema(
        operation_id="delete_work_item_work_log",
        tags=TAGS,
        summary="Delete a work log",
        description="Your own logs, or any as a project admin.",
        responses={204: OpenApiResponse(description="Deleted"), 403: OpenApiResponse(description="Not yours.")},
    )
    def delete(self, request, slug, project_id, work_item_id, pk):
        if refused := self.refusal():
            return refused
        work_log = self.work_log()
        if not can_change(request.user, self.role, work_log):
            return error(ONLY_OWN_LOGS, status.HTTP_403_FORBIDDEN)
        work_log.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ProjectTotalWorkLogs(WorkLogEndpointMixin):
    @extend_schema(
        operation_id="get_project_total_work_logs",
        tags=TAGS,
        summary="Total time logged per work item",
        description=(
            "Each work item with time logged and its total minutes, as [{issue_id, duration}], most time first. Only "
            "work items the caller can see."
        ),
        parameters=DAY_RANGE,
        responses={200: OpenApiResponse(description="[{issue_id, duration}]"), 400: OFF_OR_INVALID},
    )
    def get(self, request, slug, project_id):
        if refused := self.refusal():
            return refused
        work_logs = logged_between(visible_work_logs(request.user, slug, project_id, self.role), request.GET)
        return Response(totals_by_work_item(work_logs))


# The v1 endpoints: API keys and OAuth access tokens.


class WorkLogListCreateEndpoint(WorkLogListCreate, BaseAPIView):
    pass


class WorkLogDetailEndpoint(WorkLogDetail, BaseAPIView):
    pass


class ProjectTotalWorkLogsEndpoint(ProjectTotalWorkLogs, BaseAPIView):
    pass
