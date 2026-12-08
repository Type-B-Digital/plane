# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Work item types for the web app, which signs in with its session rather than an API key.

The type endpoints are the v1 ones (plane/typeb/api/work_item_types.py) behind session sign-in, so the app and the API
follow the same rules. Two more are for the app only: turning types on for a project (project settings), and every type
of the projects the user is in (lists that span projects show each work item's type).
"""

# Third party imports
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.app.permissions import ProjectAdminPermission, WorkspaceUserPermission
from plane.app.views.base import BaseAPIView
from plane.typeb.api import work_item_types as v1
from plane.typeb.work_item_types import WorkItemTypeSerializer, enable_work_item_types, workspace_types


class WorkItemTypeListCreateEndpoint(v1.WorkItemTypeListCreate, BaseAPIView):
    pass


class WorkItemTypeDetailEndpoint(v1.WorkItemTypeDetail, BaseAPIView):
    pass


class EnableWorkItemTypesEndpoint(v1.WorkItemTypeEndpointMixin, BaseAPIView):
    """Turns types on for the project; answers with its types (the new default one, for a project turning them on)."""

    permission_classes = [ProjectAdminPermission]

    def post(self, request, slug, project_id):
        self.project()
        enable_work_item_types(project_id)
        return Response(WorkItemTypeSerializer(self.types(), many=True).data, status=status.HTTP_200_OK)


class WorkspaceWorkItemTypesEndpoint(BaseAPIView):
    permission_classes = [WorkspaceUserPermission]

    def get(self, request, slug):
        return Response(WorkItemTypeSerializer(workspace_types(slug, request.user), many=True).data)
