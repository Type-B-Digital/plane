# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import csv
from io import StringIO
from types import SimpleNamespace
from unittest import mock

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from plane.db.models import FileAsset, Issue, State
from plane.tests.factories import ProjectFactory, UserFactory, WorkspaceFactory
from plane.typeb.storage_checks import (
    check_assets,
    extract_upload_links,
    find_upload_links,
    list_object_keys,
    upload_link_pattern,
)


class FakeS3:
    """Lists the given keys two per page, like a paginated list_objects_v2."""

    def __init__(self, keys):
        self.keys = list(keys)
        self.meta = SimpleNamespace(endpoint_url="https://account.r2.example")

    def get_paginator(self, operation):
        assert operation == "list_objects_v2"
        return self

    def paginate(self, Bucket):
        if not self.keys:
            yield {"KeyCount": 0}
        for i in range(0, len(self.keys), 2):
            yield {"Contents": [{"Key": key, "Size": 1} for key in self.keys[i : i + 2]]}


def fake_storage(keys):
    return mock.Mock(return_value=(FakeS3(keys), "plane-uploads", "https://account.r2.example"))


@pytest.mark.unit
class TestListObjectKeys:
    def test_reads_every_page(self):
        assert list_object_keys(FakeS3(["a", "b", "c"]), "plane-uploads") == {"a", "b", "c"}

    def test_empty_bucket(self):
        assert list_object_keys(FakeS3([]), "plane-uploads") == set()


@pytest.mark.unit
class TestExtractUploadLinks:
    pattern = upload_link_pattern("uploads")

    def test_relative_and_absolute_links(self):
        text = '<img src="/uploads/ws/a.png"><img src="https://plane.example.com:8443/uploads/ws/b.png">'
        assert extract_upload_links(text, self.pattern) == [
            ("/uploads/ws/a.png", "ws/a.png"),
            ("https://plane.example.com:8443/uploads/ws/b.png", "ws/b.png"),
        ]

    def test_decodes_entities_and_percent_encoding_and_drops_the_query(self):
        text = '<img src="http://plane.example.com/uploads/ws/My%20File.png?X-Amz-Signature=1&amp;b=2">'
        assert extract_upload_links(text, self.pattern) == [
            ("http://plane.example.com/uploads/ws/My%20File.png", "ws/My File.png")
        ]

    def test_ignores_other_paths(self):
        text = (
            '<img src="/api/assets/v2/static/1/"><img src="https://cdn.example.com/files/uploads/x.png">'
            '<img src="/plane-uploads/y.png"><img src="https://images.unsplash.com/photo-1">'
        )
        assert extract_upload_links(text, self.pattern) == []

    def test_reads_json_values(self):
        value = {"html": '<img src="/uploads/ws/p.png">', "nested": ["/uploads/ws/q.png"]}
        assert [key for _, key in extract_upload_links(value, self.pattern)] == ["ws/p.png", "ws/q.png"]

    def test_custom_path(self):
        pattern = upload_link_pattern("/plane-files/")
        assert extract_upload_links("/plane-files/a.png /uploads/b.png", pattern) == [("/plane-files/a.png", "a.png")]

    def test_empty(self):
        assert extract_upload_links(None, self.pattern) == []
        assert extract_upload_links("", self.pattern) == []


def make_asset(key, workspace=None, **kwargs):
    defaults = {"entity_type": FileAsset.EntityTypeContext.ISSUE_ATTACHMENT, "is_uploaded": True}
    return FileAsset.objects.create(asset=key, workspace=workspace, **{**defaults, **kwargs})


@pytest.fixture
def assets(db):
    workspace = WorkspaceFactory()
    return {
        "present": make_asset(f"{workspace.id}/present.png", workspace),
        "missing": make_asset(f"{workspace.id}/missing.png", workspace),
        "avatar": make_asset("user-avatar.png", entity_type=FileAsset.EntityTypeContext.USER_AVATAR),
        "unfinished": make_asset(f"{workspace.id}/unfinished.png", workspace, is_uploaded=False),
        "deleted": make_asset(f"{workspace.id}/deleted.png", workspace, is_deleted=True),
        "soft_deleted": make_asset(f"{workspace.id}/soft.png", workspace, deleted_at=timezone.now()),
        "workspace": workspace,
    }


@pytest.mark.unit
@pytest.mark.django_db
class TestCheckAssets:
    def test_reports_missing_uploaded_assets(self, assets):
        report = check_assets({assets["present"].asset.name})

        assert report.checked_total == 3
        assert report.checked == {"ISSUE_ATTACHMENT": 2, "USER_AVATAR": 1}
        assert report.missing_by_type == {"ISSUE_ATTACHMENT": 1, "USER_AVATAR": 1}
        assert {row.key for row in report.missing} == {assets["missing"].asset.name, "user-avatar.png"}
        assert report.unfinished == 1
        assert report.deleted == 2

        missing = next(row for row in report.missing if row.key == assets["missing"].asset.name)
        assert missing.id == str(assets["missing"].id)
        assert missing.workspace == assets["workspace"].slug

    def test_command_fails_and_lists_missing_assets(self, assets, tmp_path):
        out = StringIO()
        target = tmp_path / "missing.csv"
        storage = fake_storage([assets["present"].asset.name])
        with mock.patch("plane.typeb.management.commands.typeb_check_assets.storage_client", storage):
            with pytest.raises(CommandError, match="Uploaded assets with no object in the bucket: 2"):
                call_command("typeb_check_assets", "--csv", str(target), stdout=out)

        output = out.getvalue()
        assert 'bucket "plane-uploads"' in output
        assert assets["missing"].asset.name in output
        assert "Not checked: unfinished uploads 1, deleted assets 2." in output
        with open(target) as f:
            rows = list(csv.DictReader(f))
        assert {row["key"] for row in rows} == {assets["missing"].asset.name, "user-avatar.png"}

    def test_command_limit(self, assets):
        out = StringIO()
        with mock.patch("plane.typeb.management.commands.typeb_check_assets.storage_client", fake_storage([])):
            with pytest.raises(CommandError):
                call_command("typeb_check_assets", "--limit", "1", stdout=out)
        assert "... and 2 more" in out.getvalue()

    def test_command_passes_when_every_object_exists(self, assets):
        keys = [assets[name].asset.name for name in ("present", "missing", "avatar")]
        out = StringIO()
        with mock.patch("plane.typeb.management.commands.typeb_check_assets.storage_client", fake_storage(keys)):
            call_command("typeb_check_assets", stdout=out)
        assert "Every uploaded asset (3) has its object in the bucket." in out.getvalue()


@pytest.fixture
def legacy_links(db):
    workspace = WorkspaceFactory(logo="https://plane.example.com/uploads/ws/logo.png")
    asset = make_asset("user-new-avatar.png", entity_type=FileAsset.EntityTypeContext.USER_AVATAR)
    UserFactory(avatar="/uploads/user-old.png")
    # The avatar asset replaced the old link, so Plane no longer reads it.
    UserFactory(avatar="/uploads/user-replaced.png", avatar_asset=asset)
    UserFactory(avatar="https://lh3.googleusercontent.com/a/photo")
    project = ProjectFactory(
        workspace=workspace,
        identifier="LEG",
        cover_image="/uploads/ws/cover.png",
        description_html={"html": '<img src="/uploads/ws/project.png">'},
    )
    state = State.objects.create(name="Todo", project=project, workspace=workspace, group="backlog", default=True)
    Issue.objects.create(
        name="Old images",
        project=project,
        workspace=workspace,
        state=state,
        description_html=(
            '<p><img src="https://plane.example.com/uploads/ws/one.png"></p>'
            '<p><img src="/uploads/ws/My%20Two.png"></p><p><img src="/api/assets/v2/static/1/"></p>'
        ),
    )
    Issue.objects.create(name="New images", project=project, workspace=workspace, state=state)
    return workspace


@pytest.mark.unit
@pytest.mark.django_db
class TestFindUploadLinks:
    def test_finds_links_in_use(self, legacy_links):
        links, rows_by_source = find_upload_links()

        assert rows_by_source == {
            "User avatars": 1,
            "Workspace logos": 1,
            "Project cover images": 1,
            "Project descriptions": 1,
            "Work item descriptions": 1,
        }
        assert sorted(link.key for link in links) == [
            "user-old.png",
            "ws/My Two.png",
            "ws/cover.png",
            "ws/logo.png",
            "ws/one.png",
            "ws/project.png",
        ]
        logo = next(link for link in links if link.source == "Workspace logos")
        assert logo.workspace == legacy_links.slug
        assert logo.link == "https://plane.example.com/uploads/ws/logo.png"

    def test_command_reports_counts_and_files_missing_from_the_bucket(self, legacy_links, tmp_path):
        out = StringIO()
        target = tmp_path / "links.csv"
        storage = fake_storage(["ws/logo.png", "ws/one.png", "ws/My Two.png", "ws/cover.png", "ws/project.png"])
        with mock.patch("plane.typeb.management.commands.typeb_audit_upload_links.storage_client", storage):
            call_command("typeb_audit_upload_links", "--csv", str(target), stdout=out)

        output = out.getvalue()
        assert "Files linked: 6. In the bucket: 5. Not in it: 1." in output
        assert "not in the bucket: user-old.png" in output
        with open(target) as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 6
        assert {row["key"]: row["in_bucket"] for row in rows}["user-old.png"] == "no"

    def test_command_skip_bucket(self, legacy_links):
        out = StringIO()
        storage = mock.Mock(side_effect=AssertionError("the bucket shouldn't be read"))
        with mock.patch("plane.typeb.management.commands.typeb_audit_upload_links.storage_client", storage):
            call_command("typeb_audit_upload_links", "--skip-bucket", stdout=out)
        assert "Files linked: 6." in out.getvalue()

    def test_command_with_no_links(self, db):
        out = StringIO()
        call_command("typeb_audit_upload_links", stdout=out)
        assert 'No links to "/uploads/" found.' in out.getvalue()
