# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Intake triage in the public v1 API, at the path Plane's published API and the official MCP server use:
PATCH intake-issues/<work item id>/status/ with status, snoozed_till and duplicate_to.

The decision is saved with Plane's own intake serializer and recorded with the same activity as Plane's v1 intake
update, so accepting a work item moves it out of triage into the project's default state, as in the app. Who may
decide follows the app: project admins and workspace admins. Plane's v1 update instead applies a status for project
admins only and quietly ignores it for anyone else, workspace admins included; this endpoint refuses everyone it
can't act for with a 403, so a caller never thinks a decision was made when it wasn't.
"""

# Python imports
import json

# Django imports
from django.core.serializers.json import DjangoJSONEncoder
from django.utils import timezone

# Third party imports
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.api.serializers import IntakeIssueSerializer, IntakeIssueUpdateSerializer
from plane.api.views.base import BaseAPIView
from plane.app.permissions import ROLE, ProjectLitePermission
from plane.bgtasks.issue_activities_task import issue_activity
from plane.db.models import IntakeIssue, Project, ProjectMember, WorkspaceMember
from plane.typeb.api.views import error
from plane.utils.host import base_host

STATUSES = {-2: "pending", -1: "declined", 0: "snoozed", 1: "accepted", 2: "duplicate"}
TRIAGE_FIELDS = frozenset({"status", "snoozed_till", "duplicate_to"})
# The status endpoint also takes the intake item's source fields, as Plane's published API does.
ALLOWED_FIELDS = TRIAGE_FIELDS | {"source", "source_email"}


def can_triage(user, slug, project_id):
    """Project admins and workspace admins, as in the app."""
    return (
        ProjectMember.objects.filter(
            workspace__slug=slug, project_id=project_id, member=user, role=ROLE.ADMIN.value, is_active=True
        ).exists()
        or WorkspaceMember.objects.filter(
            workspace__slug=slug, member=user, role=ROLE.ADMIN.value, is_active=True
        ).exists()
    )


class IntakeStatusEndpoint(BaseAPIView):
    permission_classes = [ProjectLitePermission]
    # Lets the OpenAPI generator see the model; the view builds its own query.
    queryset = IntakeIssue.objects.none()

    @extend_schema(
        operation_id="update_intake_work_item_status",
        tags=["Intake"],
        summary="Accept, decline, snooze or mark an intake work item as a duplicate",
        description=(
            "status: -2 pending, -1 declined, 0 snoozed (needs snoozed_till), 1 accepted, 2 duplicate (needs "
            "duplicate_to, a work item in the same project). Accepting moves the work item into the project's default "
            "state. Project and workspace admins only."
        ),
        request=IntakeIssueUpdateSerializer,
        responses={
            200: IntakeIssueSerializer,
            400: OpenApiResponse(description="Invalid status, or a missing snoozed_till or duplicate_to."),
            403: OpenApiResponse(description="The user isn't a project or workspace admin."),
            404: OpenApiResponse(description="No intake work item with this work item id."),
        },
    )
    def patch(self, request, slug, project_id, issue_id):
        unknown = sorted(set(request.data) - ALLOWED_FIELDS)
        if unknown:
            return error(
                "Only status, snoozed_till and duplicate_to (and source and source_email) can be set here. Edit the "
                "work item itself at intake-issues/<work item id>/.",
                status.HTTP_400_BAD_REQUEST,
                fields=unknown,
            )
        if not TRIAGE_FIELDS & set(request.data):
            return error("Send a status (or snoozed_till or duplicate_to).", status.HTTP_400_BAD_REQUEST)

        decision = request.data.get("status")
        if decision is not None:
            try:
                decision = int(decision)
            except (TypeError, ValueError):
                decision = None
            if decision not in STATUSES:
                choices = ", ".join(f"{value} {name}" for value, name in STATUSES.items())
                return error(f"status must be one of: {choices}.", status.HTTP_400_BAD_REQUEST)
            if decision == 0 and not request.data.get("snoozed_till"):
                return error("Snoozing needs snoozed_till, the date to bring it back.", status.HTTP_400_BAD_REQUEST)
            if decision == 2 and not request.data.get("duplicate_to"):
                return error(
                    "Marking a duplicate needs duplicate_to, the id of the work item it duplicates.",
                    status.HTTP_400_BAD_REQUEST,
                )

        project = Project.objects.get(workspace__slug=slug, pk=project_id)
        if not project.intake_view:
            return error("Intake is not enabled for this project.", status.HTTP_400_BAD_REQUEST)
        intake_issue = IntakeIssue.objects.filter(
            workspace__slug=slug, project_id=project_id, intake__project_id=project_id, issue_id=issue_id
        ).first()
        if intake_issue is None:
            return error("Intake work item not found.", status.HTTP_404_NOT_FOUND)
        if not can_triage(request.user, slug, project_id):
            return error(
                "Only project admins can accept, decline, snooze or mark intake work items as duplicates.",
                status.HTTP_403_FORBIDDEN,
            )

        # As Plane's v1 intake update does it: the serializer moves an accepted work item into the default state.
        current_instance = json.dumps(IntakeIssueSerializer(intake_issue).data, cls=DjangoJSONEncoder)
        serializer = IntakeIssueUpdateSerializer(intake_issue, data=request.data, partial=True)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        serializer.save()
        issue_activity.delay(
            type="intake.activity.created",
            requested_data=json.dumps(request.data, cls=DjangoJSONEncoder),
            actor_id=str(request.user.id),
            issue_id=str(issue_id),
            project_id=str(project_id),
            current_instance=current_instance,
            epoch=int(timezone.now().timestamp()),
            notification=False,
            origin=base_host(request=request, is_app=True),
            intake=str(intake_issue.id),
        )
        return Response(IntakeIssueSerializer(intake_issue).data, status=status.HTTP_200_OK)
