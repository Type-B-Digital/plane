# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Type B additions to the public v1 API, mounted under /api/v1/ next to Plane's own routes: project pages and work item
page links."""

from django.urls import path

from plane.typeb.api.views import PageArchiveEndpoint, PageDetailEndpoint, PageListCreateEndpoint
from plane.typeb.api.work_item_pages import WorkItemPageLinkDetailEndpoint, WorkItemPageLinkListCreateEndpoint
from plane.typeb.api.work_items import (
    ArchivedWorkItemListEndpoint,
    WorkItemArchiveEndpoint,
    WorkItemCountEndpoint,
    WorkItemUnarchiveEndpoint,
    WorkspaceWorkItemListEndpoint,
)

urlpatterns = [
    path(
        "workspaces/<str:slug>/work-items/",
        WorkspaceWorkItemListEndpoint.as_view(http_method_names=["get"]),
        name="typeb-workspace-work-items",
    ),
    path(
        "workspaces/<str:slug>/work-items/count/",
        WorkItemCountEndpoint.as_view(http_method_names=["get"]),
        name="typeb-work-item-count",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/archived-work-items/",
        ArchivedWorkItemListEndpoint.as_view(http_method_names=["get"]),
        name="typeb-archived-work-items",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/work-items/<uuid:work_item_id>/archive/",
        WorkItemArchiveEndpoint.as_view(http_method_names=["post"]),
        name="typeb-work-item-archive",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/work-items/<uuid:work_item_id>/unarchive/",
        WorkItemUnarchiveEndpoint.as_view(http_method_names=["delete"]),
        name="typeb-work-item-unarchive",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/work-items/<uuid:work_item_id>/pages/",
        WorkItemPageLinkListCreateEndpoint.as_view(http_method_names=["get", "post"]),
        name="typeb-work-item-pages",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/work-items/<uuid:work_item_id>/pages/<uuid:pk>/",
        WorkItemPageLinkDetailEndpoint.as_view(http_method_names=["get", "delete"]),
        name="typeb-work-item-page-detail",
    ),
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
