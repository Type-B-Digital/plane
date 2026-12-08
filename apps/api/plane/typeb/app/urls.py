# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Type B additions to the web app's own API, mounted under /api/ after Plane's routes (plane.app.urls). These are
endpoints the web app already calls that Plane serves only in its paid edition."""

from django.urls import path

from plane.typeb.app.bulk_operations import BulkSubscribeWorkItemsEndpoint, BulkUpdateWorkItemsEndpoint

urlpatterns = [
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
