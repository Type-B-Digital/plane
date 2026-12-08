# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Type B's own tables. They live in this app, with its own migrations, so upstream migrations never collide."""

import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from plane.db.models import ProjectBaseModel
from plane.db.models.issue import get_default_display_filters, get_default_display_properties, get_default_filters


class WorkItemPageLink(ProjectBaseModel):
    """A page linked to a work item, as in Plane's work item pages API.

    Deleting the work item or the page soft-deletes the link with it: Plane's soft delete cascades along every
    foreign key that cascades.
    """

    issue = models.ForeignKey("db.Issue", on_delete=models.CASCADE, related_name="typeb_page_links")
    page = models.ForeignKey("db.Page", on_delete=models.CASCADE, related_name="typeb_work_item_links")

    class Meta:
        verbose_name = "Work Item Page Link"
        verbose_name_plural = "Work Item Page Links"
        db_table = "typeb_work_item_page_links"
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=["issue", "page"],
                condition=Q(deleted_at__isnull=True),
                name="typeb_work_item_page_link_unique_when_not_deleted",
            )
        ]

    def __str__(self):
        return f"{self.issue_id} -> {self.page_id}"


# The longest single entry: a week of minutes. Catches typos such as hours sent as minutes times sixty.
WORK_LOG_MAX_MINUTES = 7 * 24 * 60


class WorkLog(ProjectBaseModel):
    """Time someone spent on a work item, as in Plane's work log API. Only used where the project has time tracking
    on (Project.is_time_tracking_enabled).

    duration is in minutes. logged_at is the day the work was done, in the logger's time zone; it defaults to the day
    the entry is made. Deleting the work item soft-deletes its logs with it.
    """

    issue = models.ForeignKey("db.Issue", on_delete=models.CASCADE, related_name="typeb_work_logs")
    logged_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="typeb_work_logs")
    duration = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(WORK_LOG_MAX_MINUTES)])
    description = models.TextField(blank=True, default="")
    logged_at = models.DateField(default=timezone.localdate)

    class Meta:
        verbose_name = "Work Log"
        verbose_name_plural = "Work Logs"
        db_table = "typeb_work_logs"
        ordering = ("-logged_at", "-created_at")
        indexes = [
            models.Index(fields=["project", "logged_at"], name="typeb_work_log_project_day"),
            models.Index(fields=["issue", "logged_at"], name="typeb_work_log_issue_day"),
        ]

    def __str__(self):
        return f"{self.duration}m on {self.issue_id} by {self.logged_by_id}"


class WorkItemTemplate(ProjectBaseModel):
    """A work item template in a project, as in Plane's work item template API: what a work item made from it starts
    with, picked in the create work item form.

    template_data holds the work item's fields in the shape of Plane's v2 template_data: name, description_html,
    priority, and references by id that may stop existing (a deleted label, a member who left). Those are dropped when
    the template is read, so using the template skips them. The rules are in plane/typeb/work_item_templates.py.
    """

    name = models.CharField(max_length=255)
    short_description = models.TextField(blank=True, default="")
    template_data = models.JSONField(default=dict)

    class Meta:
        verbose_name = "Work Item Template"
        verbose_name_plural = "Work Item Templates"
        db_table = "typeb_work_item_templates"
        ordering = ("name", "created_at")

    def __str__(self):
        return f"{self.name} <{self.project_id}>"


# OAuth: lets apps such as Claude act as a person in one workspace after they approve it. The secrets (client secret,
# codes and tokens) are stored as SHA-256 hashes only, so a database copy can't be used to sign in. See
# plane/typeb/oauth/__init__.py.


class OAuthApplication(models.Model):
    """An app allowed to ask people for access, such as our shared MCP server. Made with `typeb_oauth_app create`."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    client_id = models.CharField(max_length=64, unique=True)
    client_secret_hash = models.CharField(max_length=64)
    # Exact matches only: a code is only ever sent to one of these.
    redirect_uris = models.JSONField(default=list)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "typeb_oauth_applications"
        ordering = ("created_at",)

    def __str__(self):
        return self.name


class OAuthAuthorizationCode(models.Model):
    """The one-time code an app gets after the person approves, exchanged for tokens within minutes."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code_hash = models.CharField(max_length=64, unique=True)
    application = models.ForeignKey(OAuthApplication, on_delete=models.CASCADE, related_name="codes")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="typeb_oauth_codes")
    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE, related_name="typeb_oauth_codes")
    redirect_uri = models.TextField()
    scope = models.CharField(max_length=255)
    code_challenge = models.CharField(max_length=128)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    # The connection the code made, so a second use of the code can revoke it (RFC 6749 section 4.1.2).
    connection = models.ForeignKey(
        "typeb.OAuthConnection", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "typeb_oauth_authorization_codes"


class OAuthConnection(models.Model):
    """One person's approval of one app in one workspace. Its refresh token keeps it going; revoking ends it."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    application = models.ForeignKey(OAuthApplication, on_delete=models.CASCADE, related_name="connections")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="typeb_oauth_connections")
    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE, related_name="typeb_oauth_connections")
    scope = models.CharField(max_length=255)
    refresh_token_hash = models.CharField(max_length=64, unique=True)
    refresh_expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "typeb_oauth_connections"
        ordering = ("-created_at",)

    def __str__(self):
        return f"{self.application} for {self.user_id} in {self.workspace_id}"


class OAuthAccessToken(models.Model):
    """A short-lived token the app sends to the API. Valid only while its connection is."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    connection = models.ForeignKey(OAuthConnection, on_delete=models.CASCADE, related_name="access_tokens")
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "typeb_oauth_access_tokens"

    @property
    def throttle_key(self):
        """What the API's per-key rate limit counts this token's requests under: its connection, which outlives it."""
        return f"oauth:{self.connection_id}"


def default_epic_display_filters():
    """Plane's defaults for a project's work item list, for its epics list: a list, newest first."""
    return {**get_default_display_filters(), "sub_issue": False}


def default_epic_filters():
    return get_default_filters()


def default_epic_display_properties():
    return get_default_display_properties()


class EpicUserProperty(ProjectBaseModel):
    """A person's display settings for a project's epics list (layout, grouping, ordering, shown properties, filters),
    kept apart from their settings for the project's work items (Plane's ProjectUserProperty), as Plane's paid edition
    does. Served at the web app's epics-user-properties/."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="typeb_epic_properties")
    filters = models.JSONField(default=default_epic_filters)
    display_filters = models.JSONField(default=default_epic_display_filters)
    display_properties = models.JSONField(default=default_epic_display_properties)
    rich_filters = models.JSONField(default=dict)

    class Meta:
        verbose_name = "Epic User Property"
        verbose_name_plural = "Epic User Properties"
        db_table = "typeb_epic_user_properties"
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=["user", "project"],
                condition=Q(deleted_at__isnull=True),
                name="typeb_epic_user_property_unique_when_not_deleted",
            )
        ]

    def __str__(self):
        return f"{self.user_id} {self.project_id}"
