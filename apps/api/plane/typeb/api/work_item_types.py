# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Work item types and project features in the public v1 API, at the paths and in the shapes of Plane's published v1
API (developers.plane.so: Work Item Types, Project Features), which the official SDK and MCP server call:

- projects/<id>/work-item-types/: list (a plain array) and create;
- projects/<id>/work-item-types/<id>/: get, update (PATCH) and delete;
- projects/<id>/features/: which features the project has on, and turning them on or off.

Creating a type named "Epic" (or with is_epic) turns epics on and answers with the project's epic type, which is how
the MCP server's `workitem_type resolve name=Epic` sets epics up; `features.epics` turns them on or off too.

This edition keeps types per project (Plane's "project mode"), so the workspace-level routes Plane's paid edition has
(the workspace's own type catalogue, importing its types into projects) answer as Plane does for a workspace in
project mode, with code "workspace_not_managed": the MCP server then tells the model to pass project_id. GET
workspaces/<slug>/features/ says work_item_types is false for the same reason.

The rules are in plane/typeb/work_item_types.py. The web app's endpoints (plane/typeb/app/work_item_types.py) reuse
these views with session sign-in.
"""

# Python imports
import json

# Django imports
from django.db import transaction

# Third party imports
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers, status
from rest_framework.permissions import SAFE_METHODS, BasePermission
from rest_framework.response import Response

# Module imports
from plane.api.views.base import BaseAPIView
from plane.app.permissions import ProjectAdminPermission, ProjectLitePermission, WorkspaceUserPermission
from plane.bgtasks.webhook_task import model_activity
from plane.db.models import Intake, IssueType, Project
from plane.typeb.api.views import error
from plane.typeb.epics import EPIC_TYPE_NAME, EpicNameInUse, disable_epics, enable_epics, epic_type, epics_enabled
from plane.typeb.work_item_types import (
    DEFAULT_CANT_BE_DELETED,
    TYPE_IN_USE,
    TYPES_ALWAYS_ON,
    TYPES_OFF,
    WorkItemTypeSerializer,
    WorkItemTypeWriteSerializer,
    delete_type,
    enable_work_item_types,
    lock_type,
    name_taken,
    project_types,
    work_items_with_type,
)
from plane.utils.host import base_host

TAGS = ["Work Item Types"]
NOT_MANAGED = (
    "Workspace work item types are not enabled for this workspace: work item types are made and kept per project. "
    "Pass project_id."
)


class ProjectSettingsPermission(BasePermission):
    """Project members (guests too) read. Changing is for project admins, and workspace admins who are in the project,
    as in the app's project settings."""

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return ProjectLitePermission().has_permission(request, view)
        return ProjectAdminPermission().has_permission(request, view)


class WorkItemTypeEndpointMixin:
    """The handlers are mixins: the v1 endpoints at the end of this file mix them into the v1 BaseAPIView, and
    plane/typeb/app/work_item_types.py into the web app's."""

    permission_classes = [ProjectSettingsPermission]
    # Lets the OpenAPI generator see the model; the views build their own querysets.
    queryset = IssueType.objects.none()

    def project(self):
        return Project.objects.get(workspace__slug=self.workspace_slug, pk=self.project_id, archived_at__isnull=True)

    def types(self):
        return project_types(self.project_id)

    def answer(self, issue_type, status_code=status.HTTP_200_OK):
        return Response(WorkItemTypeSerializer(issue_type).data, status=status_code)

    def name_conflict(self, data, issue_type=None):
        """409 with the other type's id when the request names a type the project already has, else None."""
        if "name" not in data:
            return None
        others = self.types().filter(name__iexact=str(data.get("name") or "").strip())
        if issue_type is not None:
            others = others.exclude(pk=issue_type.pk)
        existing = others.first()
        if existing is None:
            return None
        return error(name_taken(existing.name), status.HTTP_409_CONFLICT, id=str(existing.id))


class WorkItemTypeListCreate(WorkItemTypeEndpointMixin):
    @extend_schema(
        operation_id="list_work_item_types",
        tags=TAGS,
        summary="List a project's work item types",
        description="Every type of the project, as a plain array. Empty while the project has types off.",
        responses={200: WorkItemTypeSerializer(many=True)},
    )
    def get(self, request, slug, project_id):
        self.project()
        return Response(WorkItemTypeSerializer(self.types(), many=True).data)

    @extend_schema(
        operation_id="create_work_item_type",
        tags=TAGS,
        summary="Create a work item type",
        description="Adds a type to the project. The project must have types on. Project admins only.",
        request=WorkItemTypeWriteSerializer,
        responses={
            201: WorkItemTypeSerializer,
            400: OpenApiResponse(description="Invalid input, or the project has types off."),
            409: OpenApiResponse(description="The project has a type by that name."),
        },
    )
    def post(self, request, slug, project_id):
        project = self.project()
        name = str(request.data.get("name", "")).strip()
        if request.data.get("is_epic") is True or name.lower() == EPIC_TYPE_NAME.lower():
            # The epic type: turning epics on makes it, or reactivates it.
            existed = epic_type(project.id) is not None
            try:
                issue_type = enable_epics(project.id)
            except EpicNameInUse as exc:
                return error(str(exc), status.HTTP_409_CONFLICT)
            return self.answer(issue_type, status.HTTP_200_OK if existed else status.HTTP_201_CREATED)
        if not project.is_issue_type_enabled:
            return error(TYPES_OFF, status.HTTP_400_BAD_REQUEST)
        conflict = self.name_conflict(request.data)
        if conflict is not None:
            return conflict
        serializer = WorkItemTypeWriteSerializer(data=request.data, project_id=project.id)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        return self.answer(serializer.save(), status.HTTP_201_CREATED)


class WorkItemTypeDetail(WorkItemTypeEndpointMixin):
    def issue_type(self):
        self.project()
        return self.types().get(pk=self.kwargs["type_id"])

    @extend_schema(
        operation_id="retrieve_work_item_type",
        tags=TAGS,
        summary="Get a work item type",
        responses={200: WorkItemTypeSerializer},
    )
    def get(self, request, slug, project_id, type_id):
        return self.answer(self.issue_type())

    @extend_schema(
        operation_id="update_work_item_type",
        tags=TAGS,
        summary="Update a work item type",
        description=(
            "Changes only the fields sent. The default type must stay active; is_default true makes the type the "
            "project's default. Project admins only."
        ),
        request=WorkItemTypeWriteSerializer,
        responses={
            200: WorkItemTypeSerializer,
            400: OpenApiResponse(description="Invalid input."),
            409: OpenApiResponse(description="Another type of the project has that name."),
        },
    )
    def patch(self, request, slug, project_id, type_id):
        issue_type = self.issue_type()
        conflict = self.name_conflict(request.data, issue_type)
        if conflict is not None:
            return conflict
        serializer = WorkItemTypeWriteSerializer(issue_type, data=request.data, partial=True, project_id=project_id)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        return self.answer(serializer.save())

    @extend_schema(
        operation_id="delete_work_item_type",
        tags=TAGS,
        summary="Delete a work item type",
        description=(
            "Only a type no work item has (archived and draft ones count), and not the default. Deactivate a type "
            "that is in use instead. Project admins only."
        ),
        responses={
            204: OpenApiResponse(description="Deleted."),
            400: OpenApiResponse(description="The default type, or a type in use."),
        },
    )
    def delete(self, request, slug, project_id, type_id):
        # Checked and deleted in one transaction, with the type locked: a work item given the type meanwhile is counted.
        with transaction.atomic():
            issue_type = lock_type(self.issue_type())
            if issue_type.is_default:
                return error(DEFAULT_CANT_BE_DELETED, status.HTTP_400_BAD_REQUEST)
            in_use = work_items_with_type(issue_type).count()
            if in_use:
                return error(TYPE_IN_USE, status.HTTP_400_BAD_REQUEST, work_item_count=in_use)
            delete_type(issue_type, project_id)
        return Response(status=status.HTTP_204_NO_CONTENT)


# Project features

# Each feature in Plane's v1 shape, and the Project field that holds it.
FEATURE_FIELDS = {
    "modules": "module_view",
    "cycles": "cycle_view",
    "views": "issue_views_view",
    "pages": "page_view",
    "intakes": "intake_view",
}
# Features of Plane's paid edition this edition doesn't have: false, and refused if turned on.
UNAVAILABLE_FEATURES = {
    "workflows": "Workflows",
    "parallel_cycles": "Parallel cycles",
    "project_updates": "Project updates",
}


class ProjectFeaturesSerializer(serializers.Serializer):
    epics = serializers.BooleanField(required=False)
    modules = serializers.BooleanField(required=False)
    cycles = serializers.BooleanField(required=False)
    views = serializers.BooleanField(required=False)
    pages = serializers.BooleanField(required=False)
    intakes = serializers.BooleanField(required=False)
    work_item_types = serializers.BooleanField(required=False)

    def validate(self, attrs):
        for name, label in UNAVAILABLE_FEATURES.items():
            if self.initial_data.get(name) is True:
                raise serializers.ValidationError({name: f"{label} aren't available in this edition of Plane."})
        if attrs.get("work_item_types") is False and self.context["project"].is_issue_type_enabled:
            raise serializers.ValidationError({"work_item_types": TYPES_ALWAYS_ON})
        return attrs


def project_features(project):
    return {
        "epics": epics_enabled(project.id),
        **{name: getattr(project, field) for name, field in FEATURE_FIELDS.items()},
        "work_item_types": project.is_issue_type_enabled,
    }


class ProjectFeatures(WorkItemTypeEndpointMixin):
    @extend_schema(
        operation_id="get_project_features",
        tags=["Project Features"],
        summary="Get a project's features",
        description="Which features the project has on. epics is whether the project has an active epic type.",
    )
    def get(self, request, slug, project_id):
        return Response(project_features(self.project()))

    @extend_schema(
        operation_id="update_project_features",
        tags=["Project Features"],
        summary="Turn a project's features on or off",
        description=(
            "Changes only the features sent. Turning work_item_types on makes the project's default type and gives it "
            "to every work item; it can't be turned off again. Project admins only."
        ),
        request=ProjectFeaturesSerializer,
    )
    def patch(self, request, slug, project_id):
        project = self.project()
        serializer = ProjectFeaturesSerializer(data=request.data, context={"project": project})
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        changes = {
            FEATURE_FIELDS[name]: value
            for name, value in serializer.validated_data.items()
            if name in FEATURE_FIELDS and getattr(project, FEATURE_FIELDS[name]) != value
        }
        before = project_features(project)
        previous = {field: getattr(project, field) for field in [*FEATURE_FIELDS.values(), "is_issue_type_enabled"]}
        previous["epics"] = before["epics"]
        try:
            with transaction.atomic():
                if changes:
                    for field, value in changes.items():
                        setattr(project, field, value)
                    project.save(update_fields=[*changes, "updated_at"])
                # As Plane's project update does: a project with intake on has a default intake.
                if changes.get("intake_view") and not Intake.objects.filter(project=project, is_default=True).exists():
                    Intake.objects.create(name=f"{project.name} Intake", project=project, is_default=True)
                if serializer.validated_data.get("work_item_types"):
                    enable_work_item_types(project.id)
                if "epics" in serializer.validated_data:
                    if serializer.validated_data["epics"]:
                        enable_epics(project.id)
                    else:
                        disable_epics(project.id)
        except EpicNameInUse as exc:
            return error(str(exc), status.HTTP_409_CONFLICT)
        project.refresh_from_db()
        after = project_features(project)
        if after != before:
            requested = dict(changes)
            if after["work_item_types"] != before["work_item_types"]:
                requested["is_issue_type_enabled"] = True
            if after["epics"] != before["epics"]:
                requested["epics"] = after["epics"]
            model_activity.delay(
                model_name="project",
                model_id=str(project.id),
                requested_data=requested,
                current_instance=json.dumps({field: previous[field] for field in requested}),
                actor_id=request.user.id,
                slug=slug,
                origin=base_host(request=request, is_app=True),
            )
        return Response(after)


# Plane's workspace-level type routes, for a workspace in project mode


class WorkspaceWorkItemTypesNotManaged:
    permission_classes = [WorkspaceUserPermission]
    queryset = IssueType.objects.none()

    def refuse(self):
        return error(NOT_MANAGED, status.HTTP_400_BAD_REQUEST, code="workspace_not_managed")

    @extend_schema(exclude=True)
    def get(self, request, *args, **kwargs):
        return self.refuse()

    @extend_schema(exclude=True)
    def post(self, request, *args, **kwargs):
        return self.refuse()

    @extend_schema(exclude=True)
    def patch(self, request, *args, **kwargs):
        return self.refuse()

    @extend_schema(exclude=True)
    def delete(self, request, *args, **kwargs):
        return self.refuse()


class WorkspaceFeatures:
    """Which workspace-level features this edition has. Only work_item_types matters to the MCP server: false says
    types are kept per project."""

    permission_classes = [WorkspaceUserPermission]
    queryset = IssueType.objects.none()

    @extend_schema(exclude=True)
    def get(self, request, slug):
        return Response(
            {
                "project_grouping": False,
                "initiatives": False,
                "teams": False,
                "customers": False,
                "wiki": False,
                "pi": False,
                "work_item_types": False,
                "releases": False,
                "states_owned_by_workspace": False,
            }
        )


# The v1 endpoints


class WorkItemTypeListCreateEndpoint(WorkItemTypeListCreate, BaseAPIView):
    pass


class WorkItemTypeDetailEndpoint(WorkItemTypeDetail, BaseAPIView):
    pass


class ProjectFeaturesEndpoint(ProjectFeatures, BaseAPIView):
    pass


class WorkspaceWorkItemTypesEndpoint(WorkspaceWorkItemTypesNotManaged, BaseAPIView):
    pass


class WorkspaceFeaturesEndpoint(WorkspaceFeatures, BaseAPIView):
    pass
