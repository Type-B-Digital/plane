# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Serializers for project pages and work item page links in the public v1 API.

Field names follow Plane's published v1 API and its Python SDK, so the official MCP server and SDK work against
this fork unchanged.
"""

# Third party imports
from rest_framework import serializers

# Module imports
from plane.db.models import Page, ProjectPage
from plane.typeb.models import WorkItemPageLink
from plane.utils.content_validator import validate_html_content

EMPTY_DESCRIPTION = "<p></p>"


def clean_description_html(value):
    if not value or not value.strip():
        return EMPTY_DESCRIPTION
    is_valid, error_message, sanitized = validate_html_content(value)
    if not is_valid:
        raise serializers.ValidationError(error_message)
    return sanitized if sanitized is not None else value


def require_object(value):
    if not isinstance(value, dict):
        raise serializers.ValidationError("Must be an object.")
    return value


class PageListItemSerializer(serializers.ModelSerializer):
    parent_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = Page
        fields = [
            "id",
            "name",
            "owned_by",
            "access",
            "is_locked",
            "archived_at",
            "workspace",
            "parent_id",
            "logo_props",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class PageSerializer(serializers.ModelSerializer):
    parent_id = serializers.UUIDField(read_only=True)
    projects = serializers.SerializerMethodField()
    # Page collections are a Commercial edition feature; the fields stay so clients can rely on them.
    collection_id = serializers.SerializerMethodField()
    page_collection_id = serializers.SerializerMethodField()

    class Meta:
        model = Page
        fields = [
            "id",
            "name",
            "description_html",
            "description_stripped",
            "owned_by",
            "access",
            "color",
            "is_locked",
            "archived_at",
            "workspace",
            "projects",
            "parent_id",
            "collection_id",
            "page_collection_id",
            "logo_props",
            "view_props",
            "external_id",
            "external_source",
            "created_at",
            "updated_at",
            "created_by",
            "updated_by",
        ]
        read_only_fields = fields

    def get_projects(self, page) -> list[str]:
        return [
            str(project_id) for project_id in ProjectPage.objects.filter(page=page).values_list("project_id", flat=True)
        ]

    def get_collection_id(self, page) -> str | None:
        return None

    def get_page_collection_id(self, page) -> str | None:
        return None


class PageUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(required=False, allow_blank=True)
    description_html = serializers.CharField(required=False, allow_blank=True, trim_whitespace=False)
    access = serializers.ChoiceField(choices=Page.ACCESS_CHOICES, required=False)
    color = serializers.CharField(required=False, allow_blank=True, max_length=255)
    is_locked = serializers.BooleanField(required=False)
    logo_props = serializers.JSONField(required=False)
    view_props = serializers.JSONField(required=False)
    external_id = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=255)
    external_source = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=255)

    def validate_description_html(self, value):
        return clean_description_html(value)

    def validate_logo_props(self, value):
        return require_object(value)

    def validate_view_props(self, value):
        return require_object(value)


class PageCreateSerializer(PageUpdateSerializer):
    name = serializers.CharField(allow_blank=True)
    description_html = serializers.CharField(
        required=False, allow_blank=True, trim_whitespace=False, default=EMPTY_DESCRIPTION
    )
    parent_id = serializers.UUIDField(required=False, allow_null=True)
    collection_id = serializers.UUIDField(required=False, allow_null=True)

    def validate_collection_id(self, value):
        if value is not None:
            raise serializers.ValidationError("Page collections aren't available in this edition of Plane.")
        return value


class LinkedPageSerializer(serializers.ModelSerializer):
    """The page inside a work item page link."""

    class Meta:
        model = Page
        fields = [
            "id",
            "name",
            "description_html",
            "created_at",
            "updated_at",
            "created_by",
            "is_global",
            "logo_props",
            "archived_at",
        ]
        read_only_fields = fields


class LinkedPageListItemSerializer(LinkedPageSerializer):
    """Lists leave out the body: a work item's pages are often long, and the page API returns one in full."""

    class Meta(LinkedPageSerializer.Meta):
        fields = [field for field in LinkedPageSerializer.Meta.fields if field != "description_html"]
        read_only_fields = fields


class WorkItemPageLinkSerializer(serializers.ModelSerializer):
    page = LinkedPageSerializer(read_only=True)

    class Meta:
        model = WorkItemPageLink
        fields = ["id", "page", "issue", "project", "workspace", "created_at", "updated_at", "created_by"]
        read_only_fields = fields


class WorkItemPageLinkListItemSerializer(WorkItemPageLinkSerializer):
    page = LinkedPageListItemSerializer(read_only=True)


class WorkItemPageLinkCreateSerializer(serializers.Serializer):
    page_id = serializers.UUIDField(help_text="The page to link. It must be a page of the work item's project.")
