# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Type B's own tables. They live in this app, with its own migrations, so upstream migrations never collide."""

from django.db import models
from django.db.models import Q

from plane.db.models import ProjectBaseModel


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
