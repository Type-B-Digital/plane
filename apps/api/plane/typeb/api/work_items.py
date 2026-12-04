# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Work item filtering (PQL), counts and archiving in the public v1 API, at the paths Plane's MCP server and SDK use.

Under /api/v1/workspaces/<slug>/:

- GET projects/<id>/work-items/?pql=...                      a project's work items; without pql, Plane's own list runs
- GET projects/<id>/cycles/<id>/cycle-issues/?pql=..., and the same for modules/<id>/module-issues/
- GET work-items/?pql=...                                    across every project the user can see
- GET work-items/count/?pql=...&group_by=...&sub_group_by=...
- GET projects/<id>/archived-work-items/?pql=...
- POST projects/<id>/work-items/<id>/archive/, DELETE projects/<id>/work-items/<id>/unarchive/

Lists leave out archived, draft and intake work items, as the app's lists do, unless the query asks for them with
isArchived, isDraft or isIntake(). An invalid query returns 400 with the reason under "pql", which Plane's MCP
server turns into a correction prompt with its PQL reference.
"""

# Python imports
import json
from datetime import date

# Django imports
from django.core.serializers.json import DjangoJSONEncoder
from django.db.models import (
    Case,
    CharField,
    Count,
    Exists,
    F,
    FilteredRelation,
    Func,
    Max,
    OuterRef,
    Q,
    Subquery,
    Value,
    When,
)
from django.utils import timezone

# Third party imports
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.api.serializers import IssueSerializer
from plane.api.views.base import BaseAPIView
from plane.api.views.cycle import CycleIssueListCreateAPIEndpoint
from plane.api.views.issue import IssueListCreateAPIEndpoint, is_restricted_guest, visible_issue_q
from plane.api.views.module import ModuleIssueListCreateAPIEndpoint
from plane.app.permissions import ProjectEntityPermission, WorkspaceUserPermission
from plane.app.serializers import IssueSerializer as AppIssueSerializer
from plane.bgtasks.issue_activities_task import issue_activity
from plane.db.models import CycleIssue, FileAsset, Issue, IssueLink, ModuleIssue
from plane.typeb.pql import ARCHIVED, PQLError, build_filter, default_scope
from plane.typeb.pql.filters import linked
from plane.utils.host import base_host
from plane.utils.order_queryset import ISSUE_ORDER_BY_ALLOWLIST, sanitize_order_by

PRIORITY_ORDER = ["urgent", "high", "medium", "low", "none"]
STATE_ORDER = ["backlog", "unstarted", "started", "completed", "cancelled"]
ARCHIVABLE_STATE_GROUPS = ("completed", "cancelled")

# group_by values Plane's SDK sends, and what they count by here. Link tables are joined without removed rows.
COUNT_GROUPS = {
    "state_id": "state_id",
    "state__group": "state__group",
    "priority": "priority",
    "project_id": "project_id",
    "type_id": "type_id",
    "created_by": "created_by_id",
    "target_date": "target_date",
    "start_date": "start_date",
    "cycle_id": ("typeb_cycle", "issue_cycle", "cycle_id"),
    "labels__id": ("typeb_label", "label_issue", "label_id"),
    "assignees__id": ("typeb_assignee", "issue_assignee", "assignee_id"),
    "issue_module__module_id": ("typeb_module", "issue_module", "module_id"),
}
UNAVAILABLE_COUNT_GROUPS = {"release_work_items__release_id": "Releases", "milestone_id": "Milestones"}

PQL_PARAMETER = OpenApiParameter(
    "pql", str, description='Plane Query Language filter, as in priority = "urgent" AND assignee = currentUser().'
)
LIST_PARAMETERS = [
    PQL_PARAMETER,
    OpenApiParameter("order_by", str),
    OpenApiParameter("cursor", str),
    OpenApiParameter("per_page", int),
    OpenApiParameter("fields", str),
    OpenApiParameter("expand", str),
]


def query_problem(request):
    """A 400 for the structured `filters` parameter, which this edition doesn't support."""
    if request.GET.get("filters"):
        return Response(
            {"filters": "Structured filters aren't supported on this edition of Plane. Use pql instead."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    return None


def invalid_query(error):
    """The 400 for an invalid query. Only the error's message goes out: text written for the caller, no traceback."""
    return Response({"pql": error.message}, status=status.HTTP_400_BAD_REQUEST)


def filter_work_items(request, queryset, workspace_slug, flags=()):
    """Narrows `queryset` by the request's pql and the default scope. Raises PQLError for an invalid query."""
    flags = set(flags)
    matches = Q()
    text = request.GET.get("pql", "").strip()
    if text:
        matches, mentioned = build_filter(text, user=request.user, workspace_slug=workspace_slug)
        flags |= mentioned
    for field in ("external_id", "external_source"):
        if request.GET.get(field):
            matches &= Q(**{field: request.GET[field]})
    return queryset.filter(default_scope(flags) & matches)


def visible_work_items(user, workspace_slug):
    """Work items in the workspace's unarchived projects that `user` may see, by the v1 API's rules."""
    return Issue.objects.filter(workspace__slug=workspace_slug, project__archived_at__isnull=True).filter(
        Exists(Issue.objects.filter(pk=OuterRef("pk")).filter(visible_issue_q(user)))
    )


def count_of(queryset):
    return queryset.order_by().annotate(count=Func(F("id"), function="Count")).values("count")


def list_response(view, request, work_items):
    """Paginates work items with the annotations, ordering and serializer of Plane's own v1 list."""
    work_items = (
        work_items.annotate(
            sub_issues_count=count_of(Issue.issue_objects.filter(parent=OuterRef("id"))),
            cycle_id=Subquery(
                CycleIssue.objects.filter(issue=OuterRef("id"), deleted_at__isnull=True).values("cycle_id")[:1]
            ),
            link_count=count_of(IssueLink.objects.filter(issue=OuterRef("id"))),
            attachment_count=count_of(
                FileAsset.objects.filter(
                    issue_id=OuterRef("id"), entity_type=FileAsset.EntityTypeContext.ISSUE_ATTACHMENT
                )
            ),
        )
        .select_related("project", "workspace", "state", "parent")
        .prefetch_related("assignees", "labels")
        .distinct()
    )

    order_by = sanitize_order_by(request.GET.get("order_by", "-created_at"), ISSUE_ORDER_BY_ALLOWLIST)
    descending = order_by.startswith("-")
    field = order_by.lstrip("-")
    if field == "priority":
        ranks = PRIORITY_ORDER[::-1] if descending else PRIORITY_ORDER
        work_items = work_items.annotate(
            priority_order=Case(
                *[When(priority=priority, then=Value(i)) for i, priority in enumerate(ranks)],
                output_field=CharField(),
            )
        ).order_by("priority_order")
    elif field in ("state__name", "state__group"):
        ranks = STATE_ORDER[::-1] if descending else STATE_ORDER
        work_items = work_items.annotate(
            state_order=Case(
                *[When(state__group=group, then=Value(i)) for i, group in enumerate(ranks)],
                default=Value(len(ranks)),
                output_field=CharField(),
            )
        ).order_by("state_order")
    elif field in ("labels__name", "assignees__first_name"):
        work_items = work_items.annotate(max_values=Max(field)).order_by("-max_values" if descending else "max_values")
    else:
        work_items = work_items.order_by(order_by)

    return view.paginate(
        request=request,
        queryset=work_items,
        on_results=lambda results: IssueSerializer(results, many=True, fields=view.fields, expand=view.expand).data,
    )


def project_list_response(view, request, slug, project_id, within=Q()):
    """A project's work items (narrowed by `within`, such as one cycle's) filtered by the request's pql."""
    if problem := query_problem(request):
        return problem
    work_items = Issue.objects.filter(workspace__slug=slug, project_id=project_id, project__archived_at__isnull=True)
    if is_restricted_guest(request.user.id, project_id, slug):
        work_items = work_items.filter(created_by=request.user)
    try:
        work_items = filter_work_items(request, work_items.filter(within), slug)
    except PQLError as e:
        return invalid_query(e)
    return list_response(view, request, work_items)


# The overrides below replace Plane's views on the routes in overrides.py. Each runs Plane's own code unless the
# request has pql, which Plane's views would otherwise ignore or refuse. Plane's views document these paths.


class ProjectWorkItemListCreateEndpoint(IssueListCreateAPIEndpoint):
    @extend_schema(exclude=True)
    def get(self, request, slug, project_id):
        if not request.GET.get("pql"):
            return super().get(request, slug, project_id)
        return project_list_response(self, request, slug, project_id)

    @extend_schema(exclude=True)
    def post(self, request, slug, project_id):
        return super().post(request, slug, project_id)


class CycleWorkItemListCreateEndpoint(CycleIssueListCreateAPIEndpoint):
    @extend_schema(exclude=True)
    def get(self, request, slug, project_id, cycle_id):
        if not request.GET.get("pql"):
            return super().get(request, slug, project_id, cycle_id)
        return project_list_response(self, request, slug, project_id, linked(CycleIssue, cycle_id=cycle_id))

    @extend_schema(exclude=True)
    def post(self, request, slug, project_id, cycle_id):
        return super().post(request, slug, project_id, cycle_id)


class ModuleWorkItemListCreateEndpoint(ModuleIssueListCreateAPIEndpoint):
    @extend_schema(exclude=True)
    def get(self, request, slug, project_id, module_id):
        if not request.GET.get("pql"):
            return super().get(request, slug, project_id, module_id)
        return project_list_response(self, request, slug, project_id, linked(ModuleIssue, module_id=module_id))

    @extend_schema(exclude=True)
    def post(self, request, slug, project_id, module_id):
        return super().post(request, slug, project_id, module_id)


class WorkspaceWorkItemListEndpoint(BaseAPIView):
    permission_classes = [WorkspaceUserPermission]
    queryset = Issue.objects.none()
    use_read_replica = True

    @extend_schema(
        operation_id="list_workspace_work_items",
        tags=["Work Items"],
        summary="List work items across the workspace",
        description="Work items in every project the user can see, filtered by pql.",
        parameters=LIST_PARAMETERS,
        responses={200: IssueSerializer(many=True), 400: OpenApiResponse(description="Invalid pql")},
    )
    def get(self, request, slug):
        if problem := query_problem(request):
            return problem
        try:
            work_items = filter_work_items(request, visible_work_items(request.user, slug), slug)
        except PQLError as e:
            return invalid_query(e)
        return list_response(self, request, work_items)


def group_column(queryset, name):
    """The queryset and the column to group `name` by, joining a link table without its removed rows if needed."""
    spec = COUNT_GROUPS[name]
    if isinstance(spec, str):
        return queryset, spec
    alias, relation, column = spec
    condition = Q(**{f"{relation}__deleted_at__isnull": True})
    return queryset.annotate(**{alias: FilteredRelation(relation, condition=condition)}), f"{alias}__{column}"


def group_key(value):
    if value is None:
        return "None"
    return value.isoformat() if isinstance(value, date) else str(value)


def grouped_counts(work_items, group_by, sub_group_by):
    """Counts per group, and per sub-group inside each. A work item in two groups (two labels) counts in both."""
    work_items, column = group_column(work_items.order_by(), group_by)
    rows = work_items.values(column).annotate(count=Count("id", distinct=True)).order_by()
    groups = {group_key(row[column]): {"count": row["count"]} for row in rows}
    if sub_group_by:
        work_items, sub_column = group_column(work_items, sub_group_by)
        rows = work_items.values(column, sub_column).annotate(count=Count("id", distinct=True)).order_by()
        for row in rows:
            sub_groups = groups[group_key(row[column])].setdefault("sub_grouped_counts", {})
            sub_groups[group_key(row[sub_column])] = {"count": row["count"]}
    return groups


class WorkItemCountEndpoint(BaseAPIView):
    permission_classes = [WorkspaceUserPermission]
    queryset = Issue.objects.none()
    use_read_replica = True

    @extend_schema(
        operation_id="count_work_items",
        tags=["Work Items"],
        summary="Count work items",
        description=(
            "Counts work items the user can see across the workspace, filtered by pql, optionally grouped. "
            '"None" is the group of work items with no value.'
        ),
        parameters=[
            PQL_PARAMETER,
            OpenApiParameter("group_by", str, enum=list(COUNT_GROUPS)),
            OpenApiParameter("sub_group_by", str, enum=list(COUNT_GROUPS)),
        ],
        responses={200: OpenApiTypes.OBJECT, 400: OpenApiResponse(description="Invalid pql or grouping")},
    )
    def get(self, request, slug):
        if problem := query_problem(request):
            return problem
        group_by = request.GET.get("group_by") or None
        sub_group_by = request.GET.get("sub_group_by") or None
        for name in (group_by, sub_group_by):
            if name in UNAVAILABLE_COUNT_GROUPS:
                return self.bad_grouping(f"{UNAVAILABLE_COUNT_GROUPS[name]} aren't available in this edition of Plane.")
            if name is not None and name not in COUNT_GROUPS:
                return self.bad_grouping(f"group_by and sub_group_by take one of: {', '.join(COUNT_GROUPS)}.")
        if sub_group_by and not group_by:
            return self.bad_grouping("sub_group_by needs group_by.")
        if sub_group_by and sub_group_by == group_by:
            return self.bad_grouping("sub_group_by must differ from group_by.")

        try:
            work_items = filter_work_items(request, visible_work_items(request.user, slug), slug)
        except PQLError as e:
            return invalid_query(e)
        return Response(
            {
                "grouped_by": group_by,
                "sub_grouped_by": sub_group_by,
                "total_count": work_items.count(),
                "grouped_counts": grouped_counts(work_items, group_by, sub_group_by) if group_by else {},
            }
        )

    def bad_grouping(self, message):
        return Response({"group_by": message}, status=status.HTTP_400_BAD_REQUEST)


class ArchivedWorkItemListEndpoint(BaseAPIView):
    permission_classes = [ProjectEntityPermission]
    queryset = Issue.objects.none()
    use_read_replica = True

    @extend_schema(
        operation_id="list_archived_work_items",
        tags=["Work Items"],
        summary="List archived work items",
        description="A project's archived work items, filtered by pql.",
        parameters=LIST_PARAMETERS,
        responses={200: IssueSerializer(many=True), 400: OpenApiResponse(description="Invalid pql")},
    )
    def get(self, request, slug, project_id):
        if problem := query_problem(request):
            return problem
        work_items = Issue.objects.filter(
            workspace__slug=slug,
            project_id=project_id,
            project__archived_at__isnull=True,
            archived_at__isnull=False,
        )
        if is_restricted_guest(request.user.id, project_id, slug):
            work_items = work_items.filter(created_by=request.user)
        try:
            work_items = filter_work_items(request, work_items, slug, flags={ARCHIVED})
        except PQLError as e:
            return invalid_query(e)
        return list_response(self, request, work_items)


def record_archive_change(request, work_item, archived_at):
    """Writes the work item's activity as the app does when archiving or restoring."""
    issue_activity.delay(
        type="issue.activity.updated",
        requested_data=json.dumps(
            {"archived_at": archived_at, "automation": False} if archived_at else {"archived_at": None}
        ),
        actor_id=str(request.user.id),
        issue_id=str(work_item.id),
        project_id=str(work_item.project_id),
        current_instance=json.dumps(AppIssueSerializer(work_item).data, cls=DjangoJSONEncoder),
        epoch=int(timezone.now().timestamp()),
        notification=True,
        origin=base_host(request=request, is_app=True),
    )


class WorkItemArchiveEndpoint(BaseAPIView):
    permission_classes = [ProjectEntityPermission]
    queryset = Issue.objects.none()

    @extend_schema(
        operation_id="archive_work_item",
        tags=["Work Items"],
        summary="Archive a work item",
        description="Only work items in a completed or cancelled state can be archived.",
        request=None,
        responses={200: OpenApiTypes.OBJECT, 400: OpenApiResponse(description="Not completed or cancelled")},
    )
    def post(self, request, slug, project_id, work_item_id):
        work_item = Issue.issue_objects.select_related("state").get(
            workspace__slug=slug, project_id=project_id, pk=work_item_id
        )
        if work_item.state is None or work_item.state.group not in ARCHIVABLE_STATE_GROUPS:
            return Response(
                {"error": "Only completed or cancelled work items can be archived."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        today = timezone.now().date()
        record_archive_change(request, work_item, str(today))
        work_item.archived_at = today
        work_item.save(update_fields=["archived_at", "updated_at", "updated_by"])
        return Response({"archived_at": str(today)})


class WorkItemUnarchiveEndpoint(BaseAPIView):
    permission_classes = [ProjectEntityPermission]
    queryset = Issue.objects.none()

    @extend_schema(
        operation_id="unarchive_work_item",
        tags=["Work Items"],
        summary="Restore an archived work item",
        responses={204: OpenApiResponse(description="Restored")},
    )
    def delete(self, request, slug, project_id, work_item_id):
        work_item = Issue.objects.get(
            workspace__slug=slug,
            project_id=project_id,
            project__archived_at__isnull=True,
            archived_at__isnull=False,
            pk=work_item_id,
        )
        record_archive_change(request, work_item, None)
        work_item.archived_at = None
        work_item.save(update_fields=["archived_at", "updated_at", "updated_by"])
        return Response(status=status.HTTP_204_NO_CONTENT)
