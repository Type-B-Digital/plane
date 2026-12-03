# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Project pages in the public v1 API, following Plane's published v1 page API.

Access follows the app's page rules (ProjectPagePermission): project members only, private pages only for their
owner, guests only their own pages unless the project lets guests see everything, and members and admins may write.
"""

# Python imports
import json

# Django imports
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

# Third party imports
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.api.views.base import BaseAPIView
from plane.app.permissions import ROLE, ProjectPagePermission
from plane.app.serializers import PageBinaryUpdateSerializer
from plane.app.views.page.base import unarchive_archive_page_and_descendants
from plane.bgtasks.page_transaction_task import page_transaction
from plane.bgtasks.page_version_task import track_page_version
from plane.db.models import Page, Project, ProjectMember, ProjectPage, UserFavorite, UserRecentVisit
from plane.typeb import live
from plane.typeb.api.serializers import (
    PageCreateSerializer,
    PageListItemSerializer,
    PageSerializer,
    PageUpdateSerializer,
)
from plane.utils.error_codes import ERROR_CODES
from plane.utils.order_queryset import PAGE_ORDER_BY_ALLOWLIST, sanitize_order_by

PAGE_TYPES = ("all", "public", "private", "shared", "archived")


def error(message, status_code, **extra):
    return Response({"error": message, **extra}, status=status_code)


def project_pages_visible_to(user, slug, project_id):
    """Pages linked to this (unarchived) project that the user may see: their own and the public ones."""
    return Page.objects.filter(
        workspace__slug=slug,
        project_pages__project_id=project_id,
        project_pages__deleted_at__isnull=True,
        project_pages__project__archived_at__isnull=True,
    ).filter(Q(owned_by=user) | Q(access=Page.PUBLIC_ACCESS))


class PageBaseEndpoint(BaseAPIView):
    permission_classes = [ProjectPagePermission]
    # Lets the OpenAPI generator see the model; the views build their own querysets.
    queryset = Page.objects.none()

    def member_role(self):
        return (
            ProjectMember.objects.filter(
                workspace__slug=self.workspace_slug,
                project_id=self.project_id,
                member=self.request.user,
                is_active=True,
            )
            .values_list("role", flat=True)
            .first()
        )

    def visible_pages(self):
        return project_pages_visible_to(self.request.user, self.workspace_slug, self.project_id)

    def is_owner_or_admin(self, page):
        return page.owned_by_id == self.request.user.id or self.member_role() == ROLE.ADMIN.value

    def external_id_taken(self, external_id, external_source, exclude_id=None):
        if not external_id or not external_source:
            return None
        pages = Page.objects.filter(
            projects__id=self.project_id,
            project_pages__deleted_at__isnull=True,
            external_id=external_id,
            external_source=external_source,
        )
        if exclude_id:
            pages = pages.exclude(pk=exclude_id)
        return pages.first()


class PageListCreateEndpoint(PageBaseEndpoint):
    @extend_schema(
        operation_id="list_project_pages",
        tags=["Pages"],
        summary="List pages",
        description="List the project's pages the user can see. Archived pages are listed only with type=archived.",
        parameters=[
            OpenApiParameter("type", str, enum=PAGE_TYPES, description="Which pages to list (default all)."),
            OpenApiParameter("search", str, description="Case-insensitive match on the page name."),
            OpenApiParameter("order_by", str, description="created_at, updated_at, name or sort_order; - for desc."),
            OpenApiParameter("cursor", str),
            OpenApiParameter("per_page", int, description="1-100, default 20."),
        ],
        responses={200: PageListItemSerializer(many=True)},
    )
    def get(self, request, slug, project_id):
        page_type = request.GET.get("type", "all")
        if page_type not in PAGE_TYPES:
            return error(f"type must be one of: {', '.join(PAGE_TYPES)}.", status.HTTP_400_BAD_REQUEST)

        pages = self.visible_pages()
        if (
            self.member_role() == ROLE.GUEST.value
            and not Project.objects.filter(pk=project_id, guest_view_all_features=True).exists()
        ):
            pages = pages.filter(owned_by=request.user)

        if page_type == "archived":
            pages = pages.filter(archived_at__isnull=False)
        else:
            pages = pages.filter(archived_at__isnull=True)
        if page_type == "public":
            pages = pages.filter(access=Page.PUBLIC_ACCESS)
        elif page_type == "private":
            pages = pages.filter(access=Page.PRIVATE_ACCESS)
        elif page_type == "shared":
            # This edition has no page sharing, so nothing is shared with anyone.
            pages = pages.none()

        search = request.GET.get("search", "").strip()
        if search:
            pages = pages.filter(name__icontains=search)

        pages = pages.order_by(sanitize_order_by(request.GET.get("order_by"), PAGE_ORDER_BY_ALLOWLIST))
        return self.paginate(
            request=request,
            queryset=pages,
            on_results=lambda results: PageListItemSerializer(results, many=True).data,
            default_per_page=20,
            max_per_page=100,
        )

    @extend_schema(
        operation_id="create_project_page",
        tags=["Pages"],
        summary="Create a page",
        request=PageCreateSerializer,
        responses={201: PageSerializer, 409: OpenApiResponse(description="external_id already used")},
    )
    def post(self, request, slug, project_id):
        serializer = PageCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        data = serializer.validated_data

        parent_id = data.get("parent_id")
        if parent_id and not self.visible_pages().filter(pk=parent_id).exists():
            return error("parent_id must be a page in this project.", status.HTTP_400_BAD_REQUEST)

        existing = self.external_id_taken(data.get("external_id"), data.get("external_source"))
        if existing:
            return error(
                "A page with the same external_id and external_source already exists.",
                status.HTTP_409_CONFLICT,
                id=str(existing.id),
            )

        project = Project.objects.get(pk=project_id, workspace__slug=slug)
        optional = {field: data[field] for field in ("color", "logo_props", "view_props") if field in data}
        with transaction.atomic():
            page = Page.objects.create(
                workspace_id=project.workspace_id,
                owned_by=request.user,
                name=data["name"],
                description_html=data["description_html"],
                access=data.get("access", Page.PUBLIC_ACCESS),
                is_locked=data.get("is_locked", False),
                parent_id=parent_id,
                external_id=data.get("external_id"),
                external_source=data.get("external_source"),
                **optional,
            )
            ProjectPage.objects.create(workspace_id=project.workspace_id, project_id=project_id, page=page)

        page_transaction.delay(
            new_description_html=page.description_html, old_description_html=None, page_id=str(page.id)
        )
        return Response(PageSerializer(page).data, status=status.HTTP_201_CREATED)


class PageDetailEndpoint(PageBaseEndpoint):
    @extend_schema(operation_id="retrieve_project_page", tags=["Pages"], summary="Get a page", responses=PageSerializer)
    def get(self, request, slug, project_id, page_id):
        page = self.visible_pages().get(pk=page_id)
        return Response(PageSerializer(page).data)

    @extend_schema(exclude=True)  # Plane's schema leaves out PUT; it behaves like PATCH.
    def put(self, request, slug, project_id, page_id):
        return self.update(request, slug, project_id, page_id)

    @extend_schema(
        operation_id="update_project_page",
        tags=["Pages"],
        summary="Update a page",
        description=(
            "description_html replaces the whole body. Open editors receive the change. Fails with 400 on a locked "
            "or archived page, and with 502 or 503 if the collaboration service is unreachable or not set up."
        ),
        request=PageUpdateSerializer,
        responses=PageSerializer,
    )
    def patch(self, request, slug, project_id, page_id):
        return self.update(request, slug, project_id, page_id)

    def update(self, request, slug, project_id, page_id):
        page = self.visible_pages().get(pk=page_id)
        serializer = PageUpdateSerializer(data=request.data, partial=True)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        data = serializer.validated_data

        if page.archived_at:
            return error("The page is archived.", status.HTTP_400_BAD_REQUEST, error_code=ERROR_CODES["PAGE_ARCHIVED"])
        if "access" in data and data["access"] != page.access and page.owned_by_id != request.user.id:
            return error("Only the page's owner can change its access.", status.HTTP_403_FORBIDDEN)
        unlocking = page.is_locked and data.get("is_locked") is False
        if unlocking and not self.is_owner_or_admin(page):
            return error("Only the page's owner or a project admin can unlock it.", status.HTTP_403_FORBIDDEN)
        if page.is_locked and not unlocking and set(data) - {"is_locked"}:
            return error("The page is locked.", status.HTTP_400_BAD_REQUEST, error_code=ERROR_CODES["PAGE_LOCKED"])
        existing = self.external_id_taken(
            data.get("external_id", page.external_id), data.get("external_source", page.external_source), page.id
        )
        if existing and ("external_id" in data or "external_source" in data):
            return error(
                "A page with the same external_id and external_source already exists.",
                status.HTTP_409_CONFLICT,
                id=str(existing.id),
            )

        content_changed = "description_html" in data
        name_changed = "name" in data and data["name"] != page.name
        formats = None
        if content_changed or name_changed:
            if live.is_configured():
                try:
                    result = live.replace_page_content(
                        page=page,
                        workspace_slug=slug,
                        project_id=project_id,
                        user_id=request.user.id,
                        description_html=data["description_html"] if content_changed else None,
                        name=data["name"] if name_changed else None,
                    )
                except live.LiveServiceError as e:
                    return error(e.message, e.status_code)
                formats = PageBinaryUpdateSerializer(data=result)
                if not formats.is_valid():
                    return Response(formats.errors, status=status.HTTP_400_BAD_REQUEST)
            elif page.description_binary:
                # The page has been opened in the editor, so its stored document must change too.
                return error(live.configuration_problem(), status.HTTP_503_SERVICE_UNAVAILABLE)

        old_description_html = page.description_html
        # Only the fields this request changes are written, so an editor's save that lands meanwhile isn't undone.
        changed = {"updated_at", "updated_by"}
        if formats is not None:
            page.description_binary = formats.validated_data["description_binary"]
            page.description_html = formats.validated_data["description_html"]
            page.description_json = formats.validated_data["description_json"]
            changed |= {"description_binary", "description_html", "description_json", "description_stripped"}
        elif content_changed:
            # Never opened in the editor: the live server builds its document from this HTML on first open.
            page.description_html = data["description_html"]
            changed |= {"description_html", "description_stripped"}
        for field in (
            "name",
            "access",
            "color",
            "is_locked",
            "logo_props",
            "view_props",
            "external_id",
            "external_source",
        ):
            if field in data:
                setattr(page, field, data[field])
                changed.add(field)
        page.save(update_fields=sorted(changed))

        if page.description_html != old_description_html:
            page_transaction.delay(
                new_description_html=page.description_html,
                old_description_html=old_description_html,
                page_id=str(page.id),
            )
        if formats is not None:
            track_page_version.delay(
                page_id=str(page.id),
                existing_instance=json.dumps({"description_html": old_description_html}),
                user_id=request.user.id,
            )
        return Response(PageSerializer(page).data)

    @extend_schema(
        operation_id="delete_project_page",
        tags=["Pages"],
        summary="Delete a page",
        description="The page must be archived first. Only its owner or a project admin can delete it.",
        responses={204: None},
    )
    def delete(self, request, slug, project_id, page_id):
        page = self.visible_pages().get(pk=page_id)
        if page.archived_at is None:
            return error("Archive the page before deleting it.", status.HTTP_400_BAD_REQUEST)
        if not self.is_owner_or_admin(page):
            return error("Only the page's owner or a project admin can delete it.", status.HTTP_403_FORBIDDEN)

        with transaction.atomic():
            Page.objects.filter(
                parent_id=page_id,
                projects__id=project_id,
                project_pages__deleted_at__isnull=True,
            ).update(parent=None)
            page.delete()
            UserFavorite.objects.filter(project_id=project_id, entity_type="page", entity_identifier=page_id).delete()
            UserRecentVisit.objects.filter(project_id=project_id, entity_name="page", entity_identifier=page_id).delete(
                soft=False
            )
        return Response(status=status.HTTP_204_NO_CONTENT)


class PageArchiveEndpoint(PageBaseEndpoint):
    @extend_schema(
        operation_id="archive_project_page",
        tags=["Pages"],
        summary="Archive a page",
        description="Archives the page and its sub-pages. Only its owner or a project admin can archive it.",
        request=None,
        responses={204: None},
    )
    def post(self, request, slug, project_id, page_id):
        page = self.visible_pages().get(pk=page_id)
        if not self.is_owner_or_admin(page):
            return error("Only the page's owner or a project admin can archive it.", status.HTTP_403_FORBIDDEN)
        UserFavorite.objects.filter(project_id=project_id, entity_type="page", entity_identifier=page_id).delete()
        unarchive_archive_page_and_descendants(page.id, timezone.now().date())
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(
        operation_id="unarchive_project_page",
        tags=["Pages"],
        summary="Restore an archived page",
        description="Restores the page and its sub-pages. Fails while its parent page is archived.",
        responses={204: None},
    )
    def delete(self, request, slug, project_id, page_id):
        page = self.visible_pages().get(pk=page_id)
        if not self.is_owner_or_admin(page):
            return error("Only the page's owner or a project admin can restore it.", status.HTTP_403_FORBIDDEN)
        if page.parent_id and Page.objects.filter(pk=page.parent_id, archived_at__isnull=False).exists():
            return error("Restore the parent page first.", status.HTTP_400_BAD_REQUEST)
        unarchive_archive_page_and_descendants(page.id, None)
        return Response(status=status.HTTP_204_NO_CONTENT)
