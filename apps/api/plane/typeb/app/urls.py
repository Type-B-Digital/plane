# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Type B additions to the web app's own API, mounted under /api/ next to Plane's (plane.app.urls): endpoints the app
already calls that Plane serves only in its paid edition."""

from django.urls import path

from plane.typeb.app.active_cycles import ActiveCycleProgressEndpoint, WorkspaceActiveCyclesEndpoint
from plane.typeb.app.bulk_operations import BulkSubscribeWorkItemsEndpoint, BulkUpdateWorkItemsEndpoint

urlpatterns = [
    path(
        "workspaces/<str:slug>/active-cycles/",
        WorkspaceActiveCyclesEndpoint.as_view(http_method_names=["get"]),
        name="typeb-workspace-active-cycles",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/cycles/<uuid:cycle_id>/cycle-progress/",
        ActiveCycleProgressEndpoint.as_view(http_method_names=["get"]),
        name="typeb-cycle-progress",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/bulk-operation-issues/",
        BulkUpdateWorkItemsEndpoint.as_view(http_method_names=["post"]),
        name="typeb-bulk-operation-issues",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/bulk-subscribe-issues/",
        BulkSubscribeWorkItemsEndpoint.as_view(http_method_names=["post"]),
        name="typeb-bulk-subscribe-issues",
    ),
]
