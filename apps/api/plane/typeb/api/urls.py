# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Type B additions to the public v1 API, mounted under /api/v1/ next to Plane's own routes."""

from django.urls import path

from plane.typeb.api.views import PageArchiveEndpoint, PageDetailEndpoint, PageListCreateEndpoint

urlpatterns = [
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/pages/",
        PageListCreateEndpoint.as_view(http_method_names=["get", "post"]),
        name="typeb-project-pages",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/pages/<uuid:page_id>/",
        PageDetailEndpoint.as_view(http_method_names=["get", "put", "patch", "delete"]),
        name="typeb-project-page-detail",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/pages/<uuid:page_id>/archive/",
        PageArchiveEndpoint.as_view(http_method_names=["post", "delete"]),
        name="typeb-project-page-archive",
    ),
]
