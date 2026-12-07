# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Type B's endpoints for the web app, mounted under /api/ after Plane's own app routes (plane/urls.py). They sign in
with the app's session, as Plane's own app endpoints do. Only work logs so far."""

from django.urls import path

from plane.typeb.app.worklogs import (
    ProjectWorkLogSummaryEndpoint,
    WorkLogDetailEndpoint,
    WorkLogExportEndpoint,
    WorkLogListCreateEndpoint,
)

urlpatterns = [
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/issues/<uuid:work_item_id>/worklogs/",
        WorkLogListCreateEndpoint.as_view(http_method_names=["get", "post"]),
        name="typeb-app-worklogs",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/issues/<uuid:work_item_id>/worklogs/<uuid:pk>/",
        WorkLogDetailEndpoint.as_view(http_method_names=["get", "patch", "delete"]),
        name="typeb-app-worklog-detail",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/worklogs/summary/",
        ProjectWorkLogSummaryEndpoint.as_view(http_method_names=["get"]),
        name="typeb-app-worklog-summary",
    ),
    path(
        "workspaces/<str:slug>/worklogs/exports/",
        WorkLogExportEndpoint.as_view(http_method_names=["get", "post"]),
        name="typeb-app-worklog-exports",
    ),
]
