# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Type B's part of Plane's v2 API, mounted under /api/v2/: the paths the official MCP server's v2 tools call. Only
saved views (read-only) so far."""

from django.urls import path

from plane.typeb.api.saved_views import ProjectViewEndpoint, WorkspaceViewEndpoint

urlpatterns = [
    path(
        "workspaces/<str:slug>/views/",
        WorkspaceViewEndpoint.as_view(http_method_names=["get", "post"]),
        name="typeb-v2-workspace-views",
    ),
    path(
        "workspaces/<str:slug>/views/<uuid:view_id>/",
        WorkspaceViewEndpoint.as_view(http_method_names=["get", "patch", "delete"]),
        name="typeb-v2-workspace-view-detail",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/views/",
        ProjectViewEndpoint.as_view(http_method_names=["get", "post"]),
        name="typeb-v2-project-views",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/views/<uuid:view_id>/",
        ProjectViewEndpoint.as_view(http_method_names=["get", "patch", "delete"]),
        name="typeb-v2-project-view-detail",
    ),
]
