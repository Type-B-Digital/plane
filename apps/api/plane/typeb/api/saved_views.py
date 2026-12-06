# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Saved views, read-only, at the v2 API paths and shapes the official MCP server's view tool uses:

    GET /api/v2/workspaces/<slug>/views/[<id>/]                          workspace views
    GET /api/v2/workspaces/<slug>/projects/<project_id>/views/[<id>/]    a project's views

Views are made and changed in the app; creating, editing and deleting them here answers 405. Each view carries its
filters as PQL too (pql_filters.stripped), so a caller can fetch the view's work items with a work item list's pql: a
project view's within its project, a workspace view's across the workspace. A view whose filters can't be written as
PQL has pql_filters null and says why in pql_filters_error.

Who sees which view follows the app: a project's members see its public views and their own, and a workspace's
members see its public workspace views and their own. Guests who may see only their own work items see only their own
views.
"""

# Python imports
from uuid import UUID

# Django imports
from django.db.models import Q

# Third party imports
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.api.views.base import BaseAPIView
from plane.app.permissions import ROLE, ProjectEntityPermission, WorkspaceUserPermission
from plane.db.models import IssueView, Project, ProjectMember, WorkspaceMember
from plane.typeb.pql.views import ViewFilterError, view_pql

FIELDS = (
    "id",
    "name",
    "description",
    "query",
    "filters",
    "rich_filters",
    "display_filters",
    "display_properties",
    "pql_filters",
    "logo_props",
    "is_locked",
    "access",
    "sort_order",
    "owned_by_id",
    "project_id",
    "archived_at",
    "created_at",
    "created_by_id",
    "updated_at",
)
ORDER_BY = frozenset(
    order for field in ("name", "created_at", "updated_at", "sort_order") for order in (field, f"-{field}")
)
DEFAULT_PER_PAGE, MAX_PER_PAGE = 20, 100
READ_ONLY = "Views are read-only through the API here. Create and edit them in Plane's app."
PAGE_PARAMETERS = [
    OpenApiParameter("fields", str, description="Comma-separated fields to return, or all. id is always included."),
    OpenApiParameter("order_by", str, description="name, created_at, updated_at or sort_order; - for desc."),
    OpenApiParameter("per_page", int, description=f"1-{MAX_PER_PAGE}, default {DEFAULT_PER_PAGE}."),
    OpenApiParameter("offset", int),
    OpenApiParameter("paginate", str, description="cursor for a keyset-style page; offset pages are the default."),
    OpenApiParameter("cursor", str),
    OpenApiParameter("count", bool, description="false leaves total_count out."),
    OpenApiParameter("access", int, description="0 private, 1 public."),
    OpenApiParameter("is_locked", bool),
    OpenApiParameter("owned_by_id", str),
    OpenApiParameter("name", str, description="Views whose name contains this, ignoring case."),
]


class BadRequest(Exception):
    def __init__(self, detail):
        super().__init__(detail)
        self.detail = detail


def problem(status_code, code, detail):
    """An error in the v2 API's problem format, which the SDK reads."""
    return Response({"type": code, "code": code, "detail": detail, "status": status_code}, status=status_code)


def requested_fields(request):
    text = request.GET.get("fields", "").strip()
    if not text or text == "all":
        return FIELDS
    fields = [field.strip() for field in text.split(",") if field.strip()]
    unknown = [field for field in fields if field not in FIELDS]
    if unknown:
        raise BadRequest(f"Unknown fields: {', '.join(unknown)}. Fields: {', '.join(FIELDS)}, or all.")
    return ("id", *[field for field in fields if field != "id"])


def pql_of(view):
    try:
        return {"pql_filters": {"stripped": view_pql(view)}}
    except ViewFilterError as error:
        return {"pql_filters": None, "pql_filters_error": error.message}


def row(view, fields):
    values = {
        "id": str(view.id),
        "name": view.name,
        "description": view.description,
        "query": view.query,
        "filters": view.filters,
        "rich_filters": view.rich_filters,
        "display_filters": view.display_filters,
        "display_properties": view.display_properties,
        "logo_props": view.logo_props,
        "is_locked": view.is_locked,
        "access": view.access,
        "sort_order": view.sort_order,
        "owned_by_id": str(view.owned_by_id),
        "project_id": str(view.project_id) if view.project_id else None,
        "archived_at": view.archived_at,
        "created_at": view.created_at,
        "created_by_id": str(view.created_by_id) if view.created_by_id else None,
        "updated_at": view.updated_at,
    }
    result = {field: values[field] for field in fields if field != "pql_filters"}
    if "pql_filters" in fields:
        result.update(pql_of(view))
    return result


def number(request, name, default, low, high):
    text = request.GET.get(name, "")
    if not text:
        return default
    try:
        value = int(text)
    except ValueError:
        raise BadRequest(f"{name} must be a whole number.") from None
    if not low <= value <= high:
        raise BadRequest(f"{name} must be between {low} and {high}.")
    return value


def flag(request, name):
    text = request.GET.get(name, "").strip().lower()
    if not text:
        return None
    if text not in ("true", "false", "1", "0"):
        raise BadRequest(f"{name} must be true or false.")
    return text in ("true", "1")


def narrowed(request, views):
    access = request.GET.get("access", "").strip()
    if access:
        if access not in ("0", "1"):
            raise BadRequest("access must be 0 (private) or 1 (public).")
        views = views.filter(access=int(access))
    is_locked = flag(request, "is_locked")
    if is_locked is not None:
        views = views.filter(is_locked=is_locked)
    owned_by_id = request.GET.get("owned_by_id", "").strip()
    if owned_by_id:
        try:
            views = views.filter(owned_by_id=UUID(owned_by_id))
        except ValueError:
            raise BadRequest("owned_by_id must be a user's id.") from None
    name = request.GET.get("name", "").strip()
    if name:
        views = views.filter(name__icontains=name)
    order_by = request.GET.get("order_by", "-created_at").strip()
    if order_by not in ORDER_BY:
        raise BadRequest(f"order_by must be one of: {', '.join(sorted(ORDER_BY))}.")
    return views.order_by(order_by, "id")


def page(request, views):
    """One page of views in the v2 API's envelope: offset style by default, cursor style with paginate=cursor."""
    fields = requested_fields(request)
    views = narrowed(request, views)
    per_page = number(request, "per_page", DEFAULT_PER_PAGE, 1, MAX_PER_PAGE)
    style = request.GET.get("paginate", "").strip()
    if style not in ("", "cursor"):
        raise BadRequest("paginate must be cursor, or left out for offset pages.")
    # A cursor here is the offset of the next page, written as text; callers treat it as opaque.
    start = number(request, "cursor" if style == "cursor" else "offset", 0, 0, 10**9)
    batch = list(views[start : start + per_page + 1])
    more = len(batch) > per_page
    data = [row(view, fields) for view in batch[:per_page]]
    if style == "cursor":
        return {
            "data": data,
            "pagination": {"style": "cursor"},
            "has_more": more,
            "next_cursor": str(start + per_page) if more else None,
        }
    body = {
        "data": data,
        "pagination": {"style": "offset"},
        "next": start + per_page if more else None,
        "previous": max(start - per_page, 0) if start else None,
    }
    if flag(request, "count") is not False:
        body["total_count"] = views.count()
    return body


class SavedViewEndpoint(BaseAPIView):
    queryset = IssueView.objects.none()
    use_read_replica = True

    def visible_views(self):
        raise NotImplementedError

    def get(self, request, slug, project_id=None, view_id=None):
        try:
            if view_id is None:
                return Response(page(request, self.visible_views()))
            view = self.visible_views().filter(pk=view_id).first()
            if view is None:
                return problem(status.HTTP_404_NOT_FOUND, "not_found", "View not found.")
            return Response(row(view, requested_fields(request)))
        except BadRequest as error:
            return problem(status.HTTP_400_BAD_REQUEST, "invalid_request", error.detail)

    @extend_schema(exclude=True)
    def post(self, request, *args, **kwargs):
        return problem(status.HTTP_405_METHOD_NOT_ALLOWED, "method_not_allowed", READ_ONLY)

    @extend_schema(exclude=True)
    def patch(self, request, *args, **kwargs):
        return problem(status.HTTP_405_METHOD_NOT_ALLOWED, "method_not_allowed", READ_ONLY)

    @extend_schema(exclude=True)
    def delete(self, request, *args, **kwargs):
        return problem(status.HTTP_405_METHOD_NOT_ALLOWED, "method_not_allowed", READ_ONLY)


class WorkspaceViewEndpoint(SavedViewEndpoint):
    permission_classes = [WorkspaceUserPermission]

    def visible_views(self):
        user, slug = self.request.user, self.workspace_slug
        views = IssueView.objects.filter(workspace__slug=slug, project__isnull=True).filter(
            Q(owned_by=user) | Q(access=1)
        )
        if WorkspaceMember.objects.filter(
            workspace__slug=slug, member=user, role=ROLE.GUEST.value, is_active=True
        ).exists():
            views = views.filter(owned_by=user)
        return views

    @extend_schema(
        operation_id="list_workspace_views",
        tags=["Views"],
        summary="List or get workspace views",
        description="Views across the workspace. With a view id, that view. pql_filters holds its filters as PQL.",
        parameters=PAGE_PARAMETERS,
        responses={200: OpenApiResponse(description="A page of views, or one view.")},
    )
    def get(self, request, slug, view_id=None):
        return super().get(request, slug, view_id=view_id)


class ProjectViewEndpoint(SavedViewEndpoint):
    permission_classes = [ProjectEntityPermission]

    def visible_views(self):
        user, slug, project_id = self.request.user, self.workspace_slug, self.project_id
        views = IssueView.objects.filter(
            workspace__slug=slug, project_id=project_id, project__archived_at__isnull=True
        ).filter(Q(owned_by=user) | Q(access=1))
        restricted_guest = (
            ProjectMember.objects.filter(
                workspace__slug=slug, project_id=project_id, member=user, role=ROLE.GUEST.value, is_active=True
            ).exists()
            and not Project.objects.filter(pk=project_id, guest_view_all_features=True).exists()
        )
        if restricted_guest:
            views = views.filter(owned_by=user)
        return views

    @extend_schema(
        operation_id="list_project_views",
        tags=["Views"],
        summary="List or get a project's views",
        description="The project's views. With a view id, that view. pql_filters holds its filters as PQL.",
        parameters=PAGE_PARAMETERS,
        responses={200: OpenApiResponse(description="A page of views, or one view.")},
    )
    def get(self, request, slug, project_id, view_id=None):
        return super().get(request, slug, project_id=project_id, view_id=view_id)
