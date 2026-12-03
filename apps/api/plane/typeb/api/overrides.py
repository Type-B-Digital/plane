# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""v1 routes where our view replaces Plane's. plane/urls.py includes these before Plane's own v1 routes, so they win.

Keep this list short: each entry is a route upstream changes could move under us. Each view here subclasses Plane's
own and falls back to it for anything it doesn't add.
"""

from django.urls import path

from plane.typeb.api.work_items import ProjectWorkItemListCreateEndpoint

urlpatterns = [
    # Plane's list, plus pql filtering.
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/work-items/",
        ProjectWorkItemListCreateEndpoint.as_view(http_method_names=["get", "post"]),
        name="typeb-project-work-items",
    ),
]
