# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A project's estimate system and its values in the public v1 API, at the paths Plane's published API and the
official MCP server's project_estimate tool use.

Plane ships these views but doesn't mount them, and with good reason: they let any project member create, change and
delete the project's estimate, which the app leaves to project admins in project settings. These are Plane's views
with the app's rule: project members read, project admins (and workspace admins in the project) write.

Plane's view also takes the project's first estimate by name, which can be an archived one once a project has switched
estimate systems. These take the estimate the project uses. And they accept time estimates, which Plane's model
choices don't list.
"""

# Django imports
from django.db.models import Case, F, Value, When

# Third party imports
from rest_framework import serializers
from rest_framework.permissions import SAFE_METHODS, BasePermission

# Module imports
from plane.api.serializers import EstimateSerializer as PlaneEstimateSerializer
from plane.api.views.estimate import (
    EstimatePointDetailAPIEndpoint,
    EstimatePointListCreateAPIEndpoint,
    ProjectEstimateAPIEndpoint,
)
from plane.app.permissions import ProjectAdminPermission, ProjectLitePermission
from plane.typeb.estimates import CATEGORIES, ESTIMATE_TYPES


class EstimateSerializer(PlaneEstimateSerializer):
    """Plane's, with time among the types: its model's choices list only categories and points."""

    type = serializers.ChoiceField(choices=ESTIMATE_TYPES, default=CATEGORIES)


class EstimatePermission(BasePermission):
    """Project members read a project's estimate. Changing it is for project admins, and workspace admins who are in the
    project, as in the app's project settings."""

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return ProjectLitePermission().has_permission(request, view)
        return ProjectAdminPermission().has_permission(request, view)


class EstimateEndpoint(ProjectEstimateAPIEndpoint):
    permission_classes = [EstimatePermission]
    serializer_class = EstimateSerializer

    def get_queryset(self):
        # The estimate the project uses first, then the last one used: Plane's view orders by name.
        return (
            super()
            .get_queryset()
            .order_by(
                Case(When(id=F("project__estimate_id"), then=Value(0)), default=Value(1)),
                "-last_used",
                "-created_at",
            )
        )


class EstimatePointListCreateEndpoint(EstimatePointListCreateAPIEndpoint):
    permission_classes = [EstimatePermission]


class EstimatePointDetailEndpoint(EstimatePointDetailAPIEndpoint):
    permission_classes = [EstimatePermission]
