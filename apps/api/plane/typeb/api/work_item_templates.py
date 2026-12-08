# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Work item templates in the public v1 API, at the paths the official SDK and MCP server call:

- projects/<id>/workitems/templates/: list (a plain array) and create;
- projects/<id>/workitems/templates/<id>/: get, update (PATCH, merging template_data) and delete. The SDK's update
  leaves off the trailing slash, so both forms are routed;
- workitems/templates/: every template in the projects the caller may use them in, each with its project. Templates
  belong to projects here, so creating one needs a project;
- workitems/templates/<id>/: one of those, found without its project, to get, change or delete.

Who may do what, and what template_data holds, is in plane/typeb/work_item_templates.py. The web app's endpoints
(plane/typeb/app/) reuse these views with session sign-in.
"""

# Third party imports
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.api.views.base import BaseAPIView
from plane.app.permissions import ProjectLitePermission, WorkspaceUserPermission
from plane.db.models import Project
from plane.typeb.api.views import error
from plane.typeb.models import WorkItemTemplate
from plane.typeb.work_item_templates import (
    GUESTS_CANNOT_USE,
    ONLY_ADMINS_MANAGE,
    PROJECT_REQUIRED,
    WorkItemTemplateSerializer,
    WorkItemTemplateWriteSerializer,
    can_manage,
    can_use,
    serialized,
    template_role,
    usable_project_ids,
)

TAGS = ["Work Item Templates"]
GUEST = OpenApiResponse(description="A guest, who can't use templates.")
NOT_ADMIN = OpenApiResponse(description="Not a project admin.")
INVALID = OpenApiResponse(description="Invalid input, such as a reference the project doesn't have.")


class TemplateEndpointMixin:
    """The checks every request on a project's templates makes. The handlers below are mixins too: the v1 endpoints
    at the end of this file mix them into the v1 BaseAPIView, and plane/typeb/app/work_item_templates.py into the web
    app's."""

    # Any active project member; what each role may do is checked per request.
    permission_classes = [ProjectLitePermission]
    # Lets the OpenAPI generator see the model; the views build their own querysets.
    queryset = WorkItemTemplate.objects.none()

    def project_role(self):
        """The caller's role in the URL's project; a 404 if the project is archived."""
        Project.objects.get(workspace__slug=self.workspace_slug, pk=self.project_id, archived_at__isnull=True)
        return template_role(self.request.user, self.workspace_slug, self.project_id)

    def templates(self):
        return WorkItemTemplate.objects.filter(workspace__slug=self.workspace_slug, project_id=self.project_id)

    def target(self):
        """The template in the URL and the caller's role in its project."""
        role = self.project_role()
        return self.templates().get(pk=self.kwargs["pk"]), role


class TemplateListCreate(TemplateEndpointMixin):
    @extend_schema(
        operation_id="list_project_work_item_templates",
        tags=TAGS,
        summary="List a project's work item templates",
        description=(
            "Every template in the project, by name, as a plain array. template_data leaves out references that no "
            "longer exist. Project admins and members."
        ),
        responses={200: WorkItemTemplateSerializer(many=True), 403: GUEST},
    )
    def get(self, request, slug, project_id):
        if not can_use(self.project_role()):
            return error(GUESTS_CANNOT_USE, status.HTTP_403_FORBIDDEN)
        return Response(serialized(self.templates()))

    @extend_schema(
        operation_id="create_project_work_item_template",
        tags=TAGS,
        summary="Create a work item template",
        description=(
            "name is the template's own; template_data is what a work item made from it starts with: name, "
            "description_html, priority, state, type, estimate_point (one id each), assignees, labels and modules "
            "(lists of ids). Project admins only."
        ),
        request=WorkItemTemplateWriteSerializer,
        responses={201: WorkItemTemplateSerializer, 400: INVALID, 403: NOT_ADMIN},
    )
    def post(self, request, slug, project_id):
        if not can_manage(self.project_role()):
            return error(ONLY_ADMINS_MANAGE, status.HTTP_403_FORBIDDEN)
        serializer = WorkItemTemplateWriteSerializer(data=request.data, context={"project_id": project_id})
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        return Response(WorkItemTemplateSerializer(serializer.save()).data, status=status.HTTP_201_CREATED)


class TemplateDetail(TemplateEndpointMixin):
    @extend_schema(
        operation_id="retrieve_project_work_item_template",
        tags=TAGS,
        summary="Get a work item template",
        responses={200: WorkItemTemplateSerializer, 403: GUEST},
    )
    def get(self, request, slug, pk, project_id=None):
        template, role = self.target()
        if not can_use(role):
            return error(GUESTS_CANNOT_USE, status.HTTP_403_FORBIDDEN)
        return Response(WorkItemTemplateSerializer(template).data)

    @extend_schema(
        operation_id="update_project_work_item_template",
        tags=TAGS,
        summary="Change a work item template",
        description=(
            "Sets any of name, short_description and template_data. The template_data keys sent replace those "
            "keys; the others stay. Project admins only."
        ),
        request=WorkItemTemplateWriteSerializer,
        responses={200: WorkItemTemplateSerializer, 400: INVALID, 403: NOT_ADMIN},
    )
    def patch(self, request, slug, pk, project_id=None):
        template, role = self.target()
        if not can_manage(role):
            return error(ONLY_ADMINS_MANAGE, status.HTTP_403_FORBIDDEN)
        serializer = WorkItemTemplateWriteSerializer(
            template, data=request.data, partial=True, context={"project_id": template.project_id}
        )
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        return Response(WorkItemTemplateSerializer(serializer.save()).data)

    @extend_schema(
        operation_id="delete_project_work_item_template",
        tags=TAGS,
        summary="Delete a work item template",
        description="Work items already made from it are unchanged. Project admins only.",
        responses={204: OpenApiResponse(description="Deleted"), 403: NOT_ADMIN},
    )
    def delete(self, request, slug, pk, project_id=None):
        template, role = self.target()
        if not can_manage(role):
            return error(ONLY_ADMINS_MANAGE, status.HTTP_403_FORBIDDEN)
        template.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class WorkspaceTemplateDetail(TemplateDetail):
    """A template found by id alone, in any project the caller is in."""

    permission_classes = [WorkspaceUserPermission]

    def target(self):
        template = WorkItemTemplate.objects.get(
            workspace__slug=self.workspace_slug, pk=self.kwargs["pk"], project__archived_at__isnull=True
        )
        role = template_role(self.request.user, self.workspace_slug, template.project_id)
        if role is None:
            # Not in the project: as if it didn't exist.
            raise WorkItemTemplate.DoesNotExist
        return template, role


# The v1 endpoints: API keys and OAuth access tokens.


class TemplateListCreateEndpoint(TemplateListCreate, BaseAPIView):
    pass


class TemplateDetailEndpoint(TemplateDetail, BaseAPIView):
    pass


class WorkspaceTemplateListEndpoint(BaseAPIView):
    permission_classes = [WorkspaceUserPermission]
    queryset = WorkItemTemplate.objects.none()

    @extend_schema(
        operation_id="list_workspace_work_item_templates",
        tags=TAGS,
        summary="List work item templates across projects",
        description=(
            "The templates of every project where the caller may use them, as a plain array; each names its project."
        ),
        responses={200: WorkItemTemplateSerializer(many=True)},
    )
    def get(self, request, slug):
        templates = WorkItemTemplate.objects.filter(
            workspace__slug=slug, project_id__in=usable_project_ids(request.user, slug)
        ).order_by("project__name", "name", "created_at")
        return Response(serialized(templates))

    @extend_schema(
        operation_id="create_workspace_work_item_template",
        tags=TAGS,
        summary="Not available: templates belong to a project",
        responses={400: OpenApiResponse(description="Create the template in a project instead.")},
    )
    def post(self, request, slug):
        return error(PROJECT_REQUIRED, status.HTTP_400_BAD_REQUEST)


class WorkspaceTemplateDetailEndpoint(WorkspaceTemplateDetail, BaseAPIView):
    pass
