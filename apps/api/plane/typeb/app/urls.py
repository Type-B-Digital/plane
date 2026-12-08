# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Type B additions to the web app's own API, mounted under /api/ next to Plane's (plane.app.urls). They sign in with
the app's session, as Plane's own app endpoints do: endpoints the app already calls that Plane serves only in its paid
edition, and the ones our own pages call."""

from django.urls import path

from plane.typeb.app.active_cycles import ActiveCycleProgressEndpoint, WorkspaceActiveCyclesEndpoint
from plane.typeb.app.bulk_operations import BulkSubscribeWorkItemsEndpoint, BulkUpdateWorkItemsEndpoint
from plane.typeb.app.epics import (
    EnableEpicsEndpoint,
    EpicActivityEndpoint,
    EpicAnalyticsEndpoint,
    EpicArchiveViewSet,
    EpicAttachmentEndpoint,
    EpicCommentViewSet,
    EpicDetailListEndpoint,
    EpicLinkViewSet,
    EpicListByIdsEndpoint,
    EpicReactionViewSet,
    EpicRelationViewSet,
    EpicSubscriberViewSet,
    EpicUserPropertyEndpoint,
    EpicViewSet,
    EpicWorkItemsEndpoint,
)
from plane.typeb.app.work_item_types import (
    EnableWorkItemTypesEndpoint,
    WorkItemTypeDetailEndpoint,
    WorkItemTypeListCreateEndpoint,
    WorkspaceWorkItemTypesEndpoint,
)
from plane.typeb.app.work_item_templates import (
    WorkItemTemplateDetailEndpoint,
    WorkItemTemplateListCreateEndpoint,
    WorkspaceWorkItemTemplateDetailEndpoint,
)
from plane.typeb.app.worklogs import (
    ProjectWorkLogSummaryEndpoint,
    WorkLogDetailEndpoint,
    WorkLogExportEndpoint,
    WorkLogListCreateEndpoint,
)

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
    path(
        "workspaces/<str:slug>/work-item-types/",
        WorkspaceWorkItemTypesEndpoint.as_view(http_method_names=["get"]),
        name="typeb-app-workspace-work-item-types",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/work-item-types/",
        WorkItemTypeListCreateEndpoint.as_view(http_method_names=["get", "post"]),
        name="typeb-app-work-item-types",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/work-item-types/enable/",
        EnableWorkItemTypesEndpoint.as_view(http_method_names=["post"]),
        name="typeb-app-work-item-types-enable",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/work-item-types/<uuid:type_id>/",
        WorkItemTypeDetailEndpoint.as_view(http_method_names=["get", "patch", "delete"]),
        name="typeb-app-work-item-type-detail",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/work-item-templates/",
        WorkItemTemplateListCreateEndpoint.as_view(http_method_names=["get", "post"]),
        name="typeb-app-work-item-templates",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/work-item-templates/<uuid:pk>/",
        WorkItemTemplateDetailEndpoint.as_view(http_method_names=["get", "patch", "delete"]),
        name="typeb-app-work-item-template-detail",
    ),
    path(
        "workspaces/<str:slug>/work-item-templates/<uuid:pk>/",
        WorkspaceWorkItemTemplateDetailEndpoint.as_view(http_method_names=["get"]),
        name="typeb-app-workspace-work-item-template-detail",
    ),
]

# Epics, at the paths the web app's epic store and services call (see plane/typeb/app/epics.py).
EPIC = "workspaces/<str:slug>/projects/<uuid:project_id>/epics"
urlpatterns += [
    path(f"{EPIC}/", EpicViewSet.as_view({"get": "list", "post": "create"}), name="typeb-app-epics"),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/epics-detail/",
        EpicDetailListEndpoint.as_view(),
        name="typeb-app-epics-detail",
    ),
    path(f"{EPIC}/list/", EpicListByIdsEndpoint.as_view(), name="typeb-app-epics-by-id"),
    path(f"{EPIC}/enable/", EnableEpicsEndpoint.as_view(), name="typeb-app-epics-enable"),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/epics-user-properties/",
        EpicUserPropertyEndpoint.as_view(),
        name="typeb-app-epics-user-properties",
    ),
    path(
        f"{EPIC}/<uuid:pk>/",
        EpicViewSet.as_view({"get": "retrieve", "patch": "partial_update", "delete": "destroy"}),
        name="typeb-app-epic-detail",
    ),
    path(f"{EPIC}/<uuid:issue_id>/issues/", EpicWorkItemsEndpoint.as_view(), name="typeb-app-epic-work-items"),
    path(f"{EPIC}/<uuid:issue_id>/analytics/", EpicAnalyticsEndpoint.as_view(), name="typeb-app-epic-analytics"),
    path(f"{EPIC}/<uuid:issue_id>/history/", EpicActivityEndpoint.as_view(), name="typeb-app-epic-history"),
    path(
        f"{EPIC}/<uuid:issue_id>/comments/",
        EpicCommentViewSet.as_view({"get": "list", "post": "create"}),
        name="typeb-app-epic-comments",
    ),
    path(
        f"{EPIC}/<uuid:issue_id>/comments/<uuid:pk>/",
        EpicCommentViewSet.as_view({"get": "retrieve", "patch": "partial_update", "delete": "destroy"}),
        name="typeb-app-epic-comment",
    ),
    path(
        f"{EPIC}/<uuid:issue_id>/links/",
        EpicLinkViewSet.as_view({"get": "list", "post": "create"}),
        name="typeb-app-epic-links",
    ),
    path(
        f"{EPIC}/<uuid:issue_id>/links/<uuid:pk>/",
        EpicLinkViewSet.as_view({"get": "retrieve", "patch": "partial_update", "delete": "destroy"}),
        name="typeb-app-epic-link",
    ),
    path(
        f"{EPIC}/<uuid:issue_id>/reactions/",
        EpicReactionViewSet.as_view({"get": "list", "post": "create"}),
        name="typeb-app-epic-reactions",
    ),
    path(
        f"{EPIC}/<uuid:issue_id>/reactions/<str:reaction_code>/",
        EpicReactionViewSet.as_view({"delete": "destroy"}),
        name="typeb-app-epic-reaction",
    ),
    path(
        f"{EPIC}/<uuid:issue_id>/subscribe/",
        EpicSubscriberViewSet.as_view({"get": "subscription_status", "post": "subscribe", "delete": "unsubscribe"}),
        name="typeb-app-epic-subscribe",
    ),
    path(
        f"{EPIC}/<uuid:pk>/archive/",
        EpicArchiveViewSet.as_view({"get": "retrieve", "post": "archive", "delete": "unarchive"}),
        name="typeb-app-epic-archive",
    ),
    path(
        f"{EPIC}/<uuid:issue_id>/issue-relation/",
        EpicRelationViewSet.as_view({"get": "list", "post": "create"}),
        name="typeb-app-epic-relations",
    ),
    path(
        f"{EPIC}/<uuid:issue_id>/remove-relation/",
        EpicRelationViewSet.as_view({"post": "remove_relation"}),
        name="typeb-app-epic-remove-relation",
    ),
    path(
        "assets/v2/workspaces/<str:slug>/projects/<uuid:project_id>/epics/<uuid:issue_id>/attachments/",
        EpicAttachmentEndpoint.as_view(),
        name="typeb-app-epic-attachments",
    ),
    path(
        "assets/v2/workspaces/<str:slug>/projects/<uuid:project_id>/epics/<uuid:issue_id>/attachments/<uuid:pk>/",
        EpicAttachmentEndpoint.as_view(),
        name="typeb-app-epic-attachment",
    ),
]
