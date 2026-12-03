# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Pages linked to work items in the public v1 API, following Plane's published work item pages API.

Access follows the v1 work item link endpoints (ProjectEntityPermission): project members read, members and admins
write, and a guest limited to their own work items sees only those. A link is only ever shown to someone who may see
its page, so a private page stays hidden from everyone but its owner.
"""

# Third party imports
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.api.views.base import BaseAPIView
from plane.api.views.issue import guest_cannot_view_issue, is_restricted_guest
from plane.app.permissions import ProjectEntityPermission
from plane.db.models import Issue
from plane.typeb.api.serializers import (
    WorkItemPageLinkCreateSerializer,
    WorkItemPageLinkListItemSerializer,
    WorkItemPageLinkSerializer,
)
from plane.typeb.api.views import error, project_pages_visible_to
from plane.typeb.models import WorkItemPageLink
from plane.utils.order_queryset import sanitize_order_by

LINK_ORDER_BY_ALLOWLIST = frozenset({"created_at", "updated_at"})
LINK_OR_PAGE_ID = OpenApiParameter(
    "pk", OpenApiTypes.UUID, OpenApiParameter.PATH, description="The link id, or the linked page's id."
)


class WorkItemPageLinkBaseEndpoint(BaseAPIView):
    permission_classes = [ProjectEntityPermission]
    # Lets the OpenAPI generator see the model; the views build their own querysets.
    queryset = WorkItemPageLink.objects.none()

    def work_item(self):
        """The work item in the URL, or a 404 if it doesn't exist or the user may not see it."""
        work_item = Issue.objects.get(
            workspace__slug=self.workspace_slug,
            project_id=self.project_id,
            project__archived_at__isnull=True,
            pk=self.kwargs["work_item_id"],
        )
        if guest_cannot_view_issue(self.request.user.id, work_item, self.workspace_slug):
            raise Issue.DoesNotExist()
        return work_item

    def visible_pages(self):
        pages = project_pages_visible_to(self.request.user, self.workspace_slug, self.project_id)
        if is_restricted_guest(self.request.user.id, self.project_id, self.workspace_slug):
            pages = pages.filter(owned_by=self.request.user)
        return pages

    def links(self, work_item):
        return WorkItemPageLink.objects.filter(
            issue=work_item,
            project_id=self.project_id,
            page_id__in=self.visible_pages().values("id"),
        ).select_related("page")


class WorkItemPageLinkListCreateEndpoint(WorkItemPageLinkBaseEndpoint):
    @extend_schema(
        operation_id="list_work_item_pages",
        tags=["Work Item Pages"],
        summary="List a work item's pages",
        description="The pages linked to the work item that the user can see. Page bodies are left out.",
        parameters=[
            OpenApiParameter("order_by", str, description="created_at or updated_at; - for desc."),
            OpenApiParameter("cursor", str),
            OpenApiParameter("per_page", int, description="1-100, default 20."),
        ],
        responses={200: WorkItemPageLinkListItemSerializer(many=True)},
    )
    def get(self, request, slug, project_id, work_item_id):
        links = self.links(self.work_item()).order_by(
            sanitize_order_by(request.GET.get("order_by"), LINK_ORDER_BY_ALLOWLIST)
        )
        return self.paginate(
            request=request,
            queryset=links,
            on_results=lambda results: WorkItemPageLinkListItemSerializer(results, many=True).data,
            default_per_page=20,
            max_per_page=100,
        )

    @extend_schema(
        operation_id="create_work_item_page",
        tags=["Work Item Pages"],
        summary="Link a page to a work item",
        description="Returns 201 with the new link, or 200 with the existing one if the page is already linked.",
        request=WorkItemPageLinkCreateSerializer,
        responses={201: WorkItemPageLinkSerializer, 200: WorkItemPageLinkSerializer},
    )
    def post(self, request, slug, project_id, work_item_id):
        work_item = self.work_item()
        serializer = WorkItemPageLinkCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        page = self.visible_pages().filter(pk=serializer.validated_data["page_id"]).first()
        if page is None:
            return error("page_id must be a page in this project that you can see.", status.HTTP_400_BAD_REQUEST)

        link, created = WorkItemPageLink.objects.get_or_create(issue=work_item, page=page, project_id=project_id)
        return Response(
            WorkItemPageLinkSerializer(link).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class WorkItemPageLinkDetailEndpoint(WorkItemPageLinkBaseEndpoint):
    def link(self):
        """The link named in the URL. Plane's docs name it by page id and its SDK by link id, so either is accepted."""
        links = self.links(self.work_item())
        link = links.filter(pk=self.kwargs["pk"]).first() or links.filter(page_id=self.kwargs["pk"]).first()
        if link is None:
            raise WorkItemPageLink.DoesNotExist()
        return link

    @extend_schema(
        operation_id="retrieve_work_item_page",
        tags=["Work Item Pages"],
        summary="Get a work item's page link",
        parameters=[LINK_OR_PAGE_ID],
        responses=WorkItemPageLinkSerializer,
    )
    def get(self, request, slug, project_id, work_item_id, pk):
        return Response(WorkItemPageLinkSerializer(self.link()).data)

    @extend_schema(
        operation_id="delete_work_item_page",
        tags=["Work Item Pages"],
        summary="Unlink a page from a work item",
        description="Removes the link only; the page itself is unchanged.",
        parameters=[LINK_OR_PAGE_ID],
        responses={204: OpenApiResponse(description="Unlinked")},
    )
    def delete(self, request, slug, project_id, work_item_id, pk):
        self.link().delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
