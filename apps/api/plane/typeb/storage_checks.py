# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Checks for moving Plane's files from one S3-compatible store to another, such as MinIO to Cloudflare R2.

- ``check_assets`` finds uploaded assets whose object is missing from the bucket.
- ``find_upload_links`` finds full links to the old MinIO path (``/uploads/...``) that older Plane
  versions stored in image fields and descriptions. The proxy sent that path to MinIO, so the links
  break once MinIO is gone.
"""

# Python imports
import html
import re
from collections import Counter
from dataclasses import dataclass, field
from urllib.parse import unquote

# Django imports
from django.apps import apps
from django.db.models import JSONField, TextField
from django.db.models.functions import Cast

# Module imports
from plane.db.models import FileAsset


def storage_client():
    """Return the S3 client, bucket name and endpoint that Plane is configured with."""
    from plane.settings.storage import S3Storage

    storage = S3Storage()
    return storage.s3_client, storage.bucket_name, storage.s3_client.meta.endpoint_url


def list_object_keys(s3_client, bucket):
    """Return the key of every object in the bucket."""
    keys = set()
    for page in s3_client.get_paginator("list_objects_v2").paginate(Bucket=bucket):
        keys.update(obj["Key"] for obj in page.get("Contents", []))
    return keys


# Assets


@dataclass
class MissingAsset:
    id: str
    entity_type: str
    workspace: str
    created_at: str
    key: str


@dataclass
class AssetReport:
    checked: Counter = field(default_factory=Counter)
    missing_by_type: Counter = field(default_factory=Counter)
    missing: list = field(default_factory=list)
    # Not checked: uploads the browser never finished, and deleted assets.
    unfinished: int = 0
    deleted: int = 0

    @property
    def checked_total(self):
        return sum(self.checked.values())


def check_assets(keys):
    """Compare every uploaded, undeleted FileAsset with the bucket's object keys."""
    report = AssetReport()
    rows = (
        FileAsset.all_objects.order_by()
        .values_list(
            "id", "asset", "entity_type", "workspace__slug", "created_at", "is_uploaded", "is_deleted", "deleted_at"
        )
        .iterator(chunk_size=2000)
    )
    for asset_id, key, entity_type, workspace, created_at, is_uploaded, is_deleted, deleted_at in rows:
        if is_deleted or deleted_at is not None:
            report.deleted += 1
            continue
        if not is_uploaded:
            report.unfinished += 1
            continue

        entity_type = entity_type or "(none)"
        report.checked[entity_type] += 1
        if key not in keys:
            report.missing_by_type[entity_type] += 1
            report.missing.append(
                MissingAsset(
                    id=str(asset_id),
                    entity_type=entity_type,
                    workspace=workspace or "",
                    created_at=created_at.isoformat() if created_at else "",
                    key=key or "",
                )
            )
    return report


# Links to the old MinIO path


@dataclass(frozen=True)
class LinkSource:
    """A text column that older Plane versions may have filled with full upload links."""

    label: str
    model: str
    column: str
    # The asset foreign key that replaced the column. While it is set, Plane ignores the column.
    replaced_by: str | None = None


LINK_SOURCES = (
    LinkSource("User avatars", "db.User", "avatar", replaced_by="avatar_asset"),
    LinkSource("User cover images", "db.User", "cover_image", replaced_by="cover_image_asset"),
    LinkSource("Workspace logos", "db.Workspace", "logo", replaced_by="logo_asset"),
    LinkSource("Project cover images", "db.Project", "cover_image", replaced_by="cover_image_asset"),
    LinkSource("Project descriptions", "db.Project", "description_html"),
    LinkSource("Work item descriptions", "db.Issue", "description_html"),
    LinkSource("Work item comments", "db.IssueComment", "comment_html"),
    LinkSource("Draft work items", "db.DraftIssue", "description_html"),
    LinkSource("Module descriptions", "db.Module", "description_html"),
    LinkSource("Pages", "db.Page", "description_html"),
    LinkSource("Stickies", "db.Sticky", "description_html"),
    LinkSource("Comment descriptions", "db.Description", "description_html"),
    LinkSource("Work item description history", "db.IssueDescriptionVersion", "description_html"),
    LinkSource("Page history", "db.PageVersion", "description_html"),
    LinkSource("Comment description history", "db.DescriptionVersion", "description_html"),
)


def upload_link_pattern(path):
    """Match a link to ``/<path>/<key>`` at the root of a URL, relative or absolute, and capture the key.

    ``/uploads/`` deeper in a URL, as in ``https://cdn.example.com/files/uploads/x.png``, doesn't match.
    """
    path = path.strip("/")
    return re.compile(r"(?:https?://[^/\s\"'<>]+|(?<![\w/.:-]))/" + re.escape(path) + r"/([^\s\"'<>?#)\\]+)")


def _text_of(value):
    """Return the strings in a column value: a JSON column may hold a string, list or object."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return "\n".join(_text_of(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return "\n".join(_text_of(v) for v in value)
    return ""


def extract_upload_links(text, pattern):
    """Return (link, object key) for each upload link in the text."""
    text = _text_of(text)
    if not text:
        return []
    text = html.unescape(text)
    return [(match.group(0), unquote(match.group(1))) for match in pattern.finditer(text)]


@dataclass
class UploadLink:
    source: str
    model: str
    column: str
    row_id: str
    workspace: str
    link: str
    key: str


def _workspace_path(model):
    if model._meta.label == "db.Workspace":
        return "slug"
    names = {f.name for f in model._meta.get_fields()}
    return "workspace__slug" if "workspace" in names else None


def find_upload_links(path="uploads", sources=LINK_SOURCES):
    """Return every upload link stored in the given columns, with counts per source.

    Returns ``(links, rows_by_source)``: one ``UploadLink`` per link found, and how many
    rows of each source hold at least one.
    """
    pattern = upload_link_pattern(path)
    needle = "/" + path.strip("/") + "/"
    links = []
    rows_by_source = Counter()

    for source in sources:
        model = apps.get_model(source.model)
        queryset = model._default_manager.order_by()
        searched = source.column
        if isinstance(model._meta.get_field(source.column), JSONField):
            # Search a JSON column's text form, then read the decoded value.
            queryset = queryset.annotate(_typeb_text=Cast(source.column, output_field=TextField()))
            searched = "_typeb_text"
        queryset = queryset.filter(**{f"{searched}__contains": needle})
        if source.replaced_by:
            queryset = queryset.filter(**{f"{source.replaced_by}__isnull": True})

        workspace_path = _workspace_path(model)
        fields = ["pk", source.column] + ([workspace_path] if workspace_path else [])
        for row in queryset.values_list(*fields).iterator(chunk_size=500):
            found = extract_upload_links(row[1], pattern)
            if not found:
                continue
            rows_by_source[source.label] += 1
            workspace = (row[2] if workspace_path else "") or ""
            for link, key in found:
                links.append(
                    UploadLink(
                        source=source.label,
                        model=source.model,
                        column=source.column,
                        row_id=str(row[0]),
                        workspace=workspace,
                        link=link,
                        key=key,
                    )
                )
    return links, rows_by_source
