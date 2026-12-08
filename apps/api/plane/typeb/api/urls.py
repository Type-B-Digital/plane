# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Type B additions to the public v1 API, mounted under /api/v1/ next to Plane's own routes: project pages, work item
page links, work item queries, relations, intake triage, roles, work logs, project estimates, work item types,
project features, work item templates and epics."""

from django.urls import path

from plane.typeb.api.epics import EpicDetailEndpoint, EpicListCreateEndpoint, EpicWorkItemsEndpoint
from plane.typeb.api.estimates import EstimateEndpoint, EstimatePointDetailEndpoint, EstimatePointListCreateEndpoint
from plane.typeb.api.intake import IntakeStatusEndpoint
from plane.typeb.api.roles import RoleDetailEndpoint, RoleListEndpoint
from plane.typeb.api.relations import (
    CustomRelationDetailEndpoint,
    CustomRelationListCreateEndpoint,
    DependencyDetailEndpoint,
    DependencyListCreateEndpoint,
    RelationDefinitionDetailEndpoint,
    RelationDefinitionListEndpoint,
)
from plane.typeb.api.views import PageArchiveEndpoint, PageDetailEndpoint, PageListCreateEndpoint
from plane.typeb.api.work_item_types import (
    ProjectFeaturesEndpoint,
    WorkItemTypeDetailEndpoint,
    WorkItemTypeListCreateEndpoint,
    WorkspaceFeaturesEndpoint,
    WorkspaceWorkItemTypesEndpoint,
)
from plane.typeb.api.work_item_pages import WorkItemPageLinkDetailEndpoint, WorkItemPageLinkListCreateEndpoint
from plane.typeb.api.work_item_templates import (
    TemplateDetailEndpoint,
    TemplateListCreateEndpoint,
    WorkspaceTemplateDetailEndpoint,
    WorkspaceTemplateListEndpoint,
)
from plane.typeb.api.work_items import (
    ArchivedWorkItemListEndpoint,
    WorkItemArchiveEndpoint,
    WorkItemCountEndpoint,
    WorkItemUnarchiveEndpoint,
    WorkspaceWorkItemListEndpoint,
)
from plane.typeb.api.worklogs import ProjectTotalWorkLogsEndpoint, WorkLogDetailEndpoint, WorkLogListCreateEndpoint

# Work logs, at Plane's published paths. Plane's v1 API serves work items at both work-items/ and the older issues/.
WORK_LOG_URLS = [
    path(
        f"workspaces/<str:slug>/projects/<uuid:project_id>/{segment}/<uuid:work_item_id>/worklogs/",
        WorkLogListCreateEndpoint.as_view(http_method_names=["get", "post"]),
        name=f"typeb-{segment}-worklogs",
    )
    for segment in ("work-items", "issues")
] + [
    path(
        f"workspaces/<str:slug>/projects/<uuid:project_id>/{segment}/<uuid:work_item_id>/worklogs/<uuid:pk>/",
        WorkLogDetailEndpoint.as_view(http_method_names=["get", "patch", "delete"]),
        name=f"typeb-{segment}-worklog-detail",
    )
    for segment in ("work-items", "issues")
]

urlpatterns = WORK_LOG_URLS + [
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/total-worklogs/",
        ProjectTotalWorkLogsEndpoint.as_view(http_method_names=["get"]),
        name="typeb-project-total-worklogs",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/estimates/",
        EstimateEndpoint.as_view(http_method_names=["get", "post", "patch", "delete"]),
        name="typeb-project-estimate",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/estimates/<uuid:estimate_id>/estimate-points/",
        EstimatePointListCreateEndpoint.as_view(http_method_names=["get", "post"]),
        name="typeb-estimate-points",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/estimates/<uuid:estimate_id>/estimate-points/"
        "<uuid:estimate_point_id>/",
        EstimatePointDetailEndpoint.as_view(http_method_names=["patch", "delete"]),
        name="typeb-estimate-point-detail",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/intake-issues/<uuid:issue_id>/status/",
        IntakeStatusEndpoint.as_view(http_method_names=["patch"]),
        name="typeb-intake-status",
    ),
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
        "workspaces/<str:slug>/projects/<uuid:project_id>/work-items/<uuid:work_item_id>/dependencies/",
        DependencyListCreateEndpoint.as_view(http_method_names=["get", "post"]),
        name="typeb-work-item-dependencies",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/work-items/<uuid:work_item_id>/dependencies/"
        "<uuid:related_work_item_id>/",
        DependencyDetailEndpoint.as_view(http_method_names=["delete"]),
        name="typeb-work-item-dependency-detail",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/work-items/<uuid:work_item_id>/work-item-relations/",
        CustomRelationListCreateEndpoint.as_view(http_method_names=["get", "post"]),
        name="typeb-work-item-relations",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/work-items/<uuid:work_item_id>/work-item-relations/"
        "<uuid:related_work_item_id>/",
        CustomRelationDetailEndpoint.as_view(http_method_names=["delete"]),
        name="typeb-work-item-relation-detail",
    ),
    path(
        "workspaces/<str:slug>/roles/",
        RoleListEndpoint.as_view(http_method_names=["get"]),
        name="typeb-roles",
    ),
    path(
        "workspaces/<str:slug>/roles/<uuid:role_id>/",
        RoleDetailEndpoint.as_view(http_method_names=["get"]),
        name="typeb-role-detail",
    ),
    path(
        "workspaces/<str:slug>/work-item-relation-definitions/",
        RelationDefinitionListEndpoint.as_view(http_method_names=["get", "post"]),
        name="typeb-work-item-relation-definitions",
    ),
    path(
        "workspaces/<str:slug>/work-item-relation-definitions/<uuid:definition_id>/",
        RelationDefinitionDetailEndpoint.as_view(http_method_names=["patch", "delete"]),
        name="typeb-work-item-relation-definition-detail",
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
    # Work item types and project features
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/work-item-types/",
        WorkItemTypeListCreateEndpoint.as_view(http_method_names=["get", "post"]),
        name="typeb-work-item-types",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/work-item-types/<uuid:type_id>/",
        WorkItemTypeDetailEndpoint.as_view(http_method_names=["get", "patch", "delete"]),
        name="typeb-work-item-type-detail",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/features/",
        ProjectFeaturesEndpoint.as_view(http_method_names=["get", "patch"]),
        name="typeb-project-features",
    ),
    # Plane's workspace-level type routes: this edition keeps types per project (see work_item_types.py).
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/import-work-item-types/",
        WorkspaceWorkItemTypesEndpoint.as_view(http_method_names=["post"]),
        name="typeb-import-work-item-types",
    ),
    path(
        "workspaces/<str:slug>/work-item-types/",
        WorkspaceWorkItemTypesEndpoint.as_view(http_method_names=["get", "post"]),
        name="typeb-workspace-work-item-types",
    ),
    path(
        "workspaces/<str:slug>/work-item-types/<uuid:type_id>/",
        WorkspaceWorkItemTypesEndpoint.as_view(http_method_names=["get", "patch", "delete"]),
        name="typeb-workspace-work-item-type-detail",
    ),
    path(
        "workspaces/<str:slug>/features/",
        WorkspaceFeaturesEndpoint.as_view(http_method_names=["get"]),
        name="typeb-workspace-features",
    ),
    # Epics
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/epics/",
        EpicListCreateEndpoint.as_view(http_method_names=["get", "post"]),
        name="typeb-epics",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/epics/<uuid:pk>/",
        EpicDetailEndpoint.as_view(http_method_names=["get", "patch", "delete"]),
        name="typeb-epic-detail",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/epics/<uuid:epic_id>/issues/",
        EpicWorkItemsEndpoint.as_view(http_method_names=["get", "post"]),
        name="typeb-epic-work-items",
    ),
]

# Work item templates, at the paths the SDK calls. Its project template update leaves off the trailing slash, and
# Django can't redirect a PATCH, so the paths by id are routed with and without it.
TEMPLATE_URLS = [
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/workitems/templates/",
        TemplateListCreateEndpoint.as_view(http_method_names=["get", "post"]),
        name="typeb-project-work-item-templates",
    ),
    path(
        "workspaces/<str:slug>/workitems/templates/",
        WorkspaceTemplateListEndpoint.as_view(http_method_names=["get", "post"]),
        name="typeb-workspace-work-item-templates",
    ),
]
for slash in ("/", ""):
    TEMPLATE_URLS += [
        path(
            f"workspaces/<str:slug>/projects/<uuid:project_id>/workitems/templates/<uuid:pk>{slash}",
            TemplateDetailEndpoint.as_view(http_method_names=["get", "patch", "delete"]),
            name=f"typeb-project-work-item-template-detail{'' if slash else '-no-slash'}",
        ),
        path(
            f"workspaces/<str:slug>/workitems/templates/<uuid:pk>{slash}",
            WorkspaceTemplateDetailEndpoint.as_view(http_method_names=["get", "patch", "delete"]),
            name=f"typeb-workspace-work-item-template-detail{'' if slash else '-no-slash'}",
        ),
    ]

urlpatterns += TEMPLATE_URLS
