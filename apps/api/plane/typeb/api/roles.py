# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Role definitions in the public v1 API, read-only, at the paths Plane's published API and the official MCP server
use: GET workspaces/<slug>/roles/ and roles/<id>/.

This edition has three fixed roles, the same in a workspace and in its projects: Admin, Member and Guest. They're
listed once per namespace ("workspace" and "project") with fixed ids, the same in every workspace. Giving or changing
roles happens in the app.
"""

# Python imports
from uuid import UUID, uuid5

# Third party imports
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.api.views.base import BaseAPIView
from plane.app.permissions import ROLE, WorkspaceUserPermission
from plane.db.models import ProjectMember, WorkspaceMember
from plane.typeb.api.views import error

ROLE_NAMESPACE = UUID("8a1d1f4e-52c2-4b2e-9d55-6f0f3f6a2c17")
NAMESPACES = ("workspace", "project")
DESCRIPTIONS = {
    ("workspace", "admin"): "Manages the workspace, its members and its settings.",
    ("workspace", "member"): "A regular member of the workspace.",
    ("workspace", "guest"): "A guest of the workspace, with limited access.",
    ("project", "admin"): "Full access to the project, including its settings, members and intake triage.",
    ("project", "member"): "Creates and edits the project's work items and other content.",
    ("project", "guest"): "Views the project. If the project limits guests, sees only the work items they created.",
}
LEVELS = {"admin": ROLE.ADMIN.value, "member": ROLE.MEMBER.value, "guest": ROLE.GUEST.value}
ROLES = [
    {
        "id": str(uuid5(ROLE_NAMESPACE, f"{namespace}:{slug}")),
        "name": slug.capitalize(),
        "slug": slug,
        "namespace": namespace,
        "level": level,
        "description": DESCRIPTIONS[(namespace, slug)],
        "is_default": True,
        "sort_order": index,
    }
    for namespace in NAMESPACES
    for index, (slug, level) in enumerate(LEVELS.items())
]
ROLES_BY_ID = {role["id"]: role for role in ROLES}


def with_member_count(role, workspace_slug):
    members = WorkspaceMember if role["namespace"] == "workspace" else ProjectMember
    count = members.objects.filter(workspace__slug=workspace_slug, role=role["level"], is_active=True).count()
    return {**role, "member_count": count}


class RoleListEndpoint(BaseAPIView):
    permission_classes = [WorkspaceUserPermission]
    queryset = WorkspaceMember.objects.none()

    @extend_schema(
        operation_id="list_roles",
        tags=["Roles"],
        summary="List roles",
        description=(
            "This edition's fixed roles, Admin, Member and Guest, for the workspace and for projects. member_count is "
            "the number of active memberships with that role: of the workspace, or of any of its projects."
        ),
        parameters=[OpenApiParameter("namespace", str, description="workspace or project; both when left out.")],
        responses={200: OpenApiResponse(description="One page holding every role.")},
    )
    def get(self, request, slug):
        namespace = request.GET.get("namespace", "").strip().lower()
        if namespace and namespace not in NAMESPACES:
            return error("namespace must be workspace or project.", status.HTTP_400_BAD_REQUEST)
        results = [with_member_count(role, slug) for role in ROLES if not namespace or role["namespace"] == namespace]
        return Response(
            {
                "grouped_by": None,
                "sub_grouped_by": None,
                "total_count": len(results),
                "next_cursor": f"{len(results)}:1:0",
                "prev_cursor": f"{len(results)}:-1:1",
                "next_page_results": False,
                "prev_page_results": False,
                "count": len(results),
                "total_pages": 1,
                "total_results": len(results),
                "extra_stats": None,
                "results": results,
            }
        )


class RoleDetailEndpoint(BaseAPIView):
    permission_classes = [WorkspaceUserPermission]
    queryset = WorkspaceMember.objects.none()

    @extend_schema(
        operation_id="retrieve_role",
        tags=["Roles"],
        summary="Get a role",
        responses={200: OpenApiResponse(description="The role."), 404: OpenApiResponse(description="No such role.")},
    )
    def get(self, request, slug, role_id):
        role = ROLES_BY_ID.get(str(role_id))
        if role is None:
            return error("Role not found.", status.HTTP_404_NOT_FOUND)
        return Response(with_member_count(role, slug))
