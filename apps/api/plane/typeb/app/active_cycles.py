# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Every active cycle in a workspace on one page: the two endpoints the web app's workspace "Active cycles" page calls,
at the paths and in the shapes the app already expects (CycleService.workspaceActiveCycles and
workspaceActiveCyclesProgressPro). Plane serves them only in its paid edition.

    GET /api/workspaces/<slug>/active-cycles/?per_page=&cursor=
    GET /api/workspaces/<slug>/projects/<project_id>/cycles/<cycle_id>/cycle-progress/

A cycle is active when now falls between its start and end dates, as on a project's Cycles page, so a cycle without
both dates never is. The list holds the active cycles of the projects the caller is an active member of, with any role,
and leaves out archived and deleted projects and cycles, and projects with the Cycles feature turned off, whose cycles
the app doesn't show; workspace admins see only their own projects' cycles too, as in each project. It is paginated
like the app's other cursor lists. Each row has the fields of a project's cycle list (cycles/?cycle_view=current),
counted the same way, its dates in its project's time zone, and a project_detail.

cycle-progress gives in one answer what a project's active cycle loads in three: the work item and estimate counts of
cycles/<id>/progress/ (Plane's CycleProgressEndpoint) and the "issues" and "points" analytics of cycles/<id>/analytics/
(CycleAnalyticsEndpoint), as distribution and estimate_distribution. It runs those views of Plane's rather than copies
of them, so its numbers are always the project's own. A cycle without both dates has no burndown, so it gets the counts
alone, as Plane's analytics refuses such a cycle. Archived cycles and cycles of archived projects answer 404.
"""

# Python imports
from urllib.parse import urlencode

# Django imports
from django.contrib.postgres.aggregates import ArrayAgg
from django.contrib.postgres.fields import ArrayField
from django.db.models import CharField, Count, Exists, OuterRef, Q, UUIDField, Value
from django.db.models.functions import Coalesce, Lower
from django.http import QueryDict
from django.utils import timezone

# Third party imports
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.app.permissions import ROLE, allow_permission
from plane.app.views.base import BaseAPIView
from plane.app.views.cycle.base import CycleAnalyticsEndpoint, CycleProgressEndpoint
from plane.db.models import Cycle, ProjectMember, UserFavorite
from plane.utils.timezone_converter import user_timezone_converter

# The fields of a project's cycle list (CycleViewSet.list with cycle_view=current), in its order.
CYCLE_FIELDS = (
    "id",
    "workspace_id",
    "project_id",
    "name",
    "description",
    "start_date",
    "end_date",
    "owned_by_id",
    "view_props",
    "sort_order",
    "external_source",
    "external_id",
    "progress_snapshot",
    "logo_props",
    "is_favorite",
    "total_issues",
    "completed_issues",
    "cancelled_issues",
    "assignee_ids",
    "status",
    "version",
    "created_by",
)
PROJECT_FIELDS = ("name", "identifier", "logo_props")
DATE_FIELDS = ["start_date", "end_date"]


def active_cycles(user, slug):
    """The active cycles of `user`'s projects in workspace `slug`, annotated as CycleViewSet annotates a project's."""
    now = timezone.now()
    is_member = ProjectMember.objects.filter(project_id=OuterRef("project_id"), member=user, is_active=True)
    is_favorite = UserFavorite.objects.filter(
        user=user,
        entity_type="cycle",
        entity_identifier=OuterRef("pk"),
        project_id=OuterRef("project_id"),
    )
    # The work items CycleViewSet counts: in the cycle now, not archived, drafts or deleted.
    counted = Q(
        issue_cycle__issue__archived_at__isnull=True,
        issue_cycle__issue__is_draft=False,
        issue_cycle__deleted_at__isnull=True,
        issue_cycle__issue__deleted_at__isnull=True,
    )
    return (
        Cycle.objects.filter(
            workspace__slug=slug,
            archived_at__isnull=True,
            project__archived_at__isnull=True,
            project__deleted_at__isnull=True,
            project__cycle_view=True,
            start_date__lte=now,
            end_date__gte=now,
        )
        .filter(Exists(is_member))
        .annotate(is_favorite=Exists(is_favorite))
        .annotate(total_issues=Count("issue_cycle__issue__id", distinct=True, filter=counted))
        .annotate(
            completed_issues=Count(
                "issue_cycle__issue__id",
                distinct=True,
                filter=counted & Q(issue_cycle__issue__state__group="completed"),
            )
        )
        .annotate(
            cancelled_issues=Count(
                "issue_cycle__issue__id",
                distinct=True,
                filter=counted & Q(issue_cycle__issue__state__group="cancelled"),
            )
        )
        .annotate(
            assignee_ids=Coalesce(
                ArrayAgg(
                    "issue_cycle__issue__assignees__id",
                    distinct=True,
                    filter=~Q(issue_cycle__issue__assignees__id__isnull=True)
                    & Q(issue_cycle__issue__issue_assignee__deleted_at__isnull=True),
                ),
                Value([], output_field=ArrayField(UUIDField())),
            )
        )
        # CycleViewSet's status for a cycle between its dates.
        .annotate(status=Value("CURRENT", output_field=CharField()))
        .order_by(Lower("project__name"), "start_date", "name", "id")
    )


def to_rows(cycles):
    """List rows for a page of active_cycles(...).values(...): dates in the project's time zone, and its details."""
    rows = []
    for cycle in cycles:
        project_timezone = cycle.pop("project__timezone") or "UTC"
        project = {field: cycle.pop(f"project__{field}") for field in PROJECT_FIELDS}
        row = user_timezone_converter(cycle, DATE_FIELDS, project_timezone)
        row["project_detail"] = {"id": row["project_id"], **project}
        rows.append(row)
    return rows


class WorkspaceActiveCyclesEndpoint(BaseAPIView):
    @allow_permission([ROLE.ADMIN, ROLE.MEMBER, ROLE.GUEST], level="WORKSPACE")
    def get(self, request, slug):
        cycles = active_cycles(request.user, slug).values(
            *CYCLE_FIELDS, "project__timezone", *(f"project__{field}" for field in PROJECT_FIELDS)
        )
        return self.paginate(
            request=request,
            queryset=cycles,
            on_results=to_rows,
            default_per_page=20,
            max_per_page=100,
        )


class _WithQuery:
    """`request` with `query` as its query string. Everything else, the user included, is the request's own."""

    def __init__(self, request, query):
        self._request = request
        self.GET = self.query_params = QueryDict(urlencode(query))

    def __getattr__(self, name):
        return getattr(self._request, name)


def run_plane_view(view_class, request, query=None, **kwargs):
    """Runs the GET of one of Plane's project cycle views for `request`, as the app would with `query`. The view checks
    the caller's project role itself, as it always does."""
    return view_class().get(_WithQuery(request, query or {}), **kwargs)


class ActiveCycleProgressEndpoint(BaseAPIView):
    @allow_permission([ROLE.ADMIN, ROLE.MEMBER, ROLE.GUEST])
    def get(self, request, slug, project_id, cycle_id):
        cycle = Cycle.objects.filter(
            workspace__slug=slug,
            project_id=project_id,
            pk=cycle_id,
            archived_at__isnull=True,
            project__archived_at__isnull=True,
        ).first()
        if cycle is None:
            return Response({"error": "Cycle not found"}, status=status.HTTP_404_NOT_FOUND)

        ids = {"slug": slug, "project_id": project_id, "cycle_id": cycle_id}
        progress = run_plane_view(CycleProgressEndpoint, request, **ids)
        if progress.status_code != status.HTTP_200_OK:
            return progress
        data = dict(progress.data)
        if cycle.start_date and cycle.end_date:
            for key, analytic_type in (("distribution", "issues"), ("estimate_distribution", "points")):
                analytics = run_plane_view(CycleAnalyticsEndpoint, request, {"type": analytic_type}, **ids)
                if analytics.status_code != status.HTTP_200_OK:
                    return analytics
                data[key] = analytics.data
        return Response(data, status=status.HTTP_200_OK)
