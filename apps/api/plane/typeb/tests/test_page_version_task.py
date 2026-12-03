# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Page version history (makeplane/plane#10150).

track_page_version read Page.description after it was renamed to description_json, and its catch-all swallowed the
AttributeError, so no version was ever saved. This test lives in our app rather than next to upstream's tests, so
merging upstream's own fix and test later doesn't conflict.
"""

import json
from datetime import timedelta

import pytest
from django.utils import timezone

from plane.bgtasks.page_version_task import PAGE_VERSION_TASK_TIMEOUT, track_page_version
from plane.db.models import Page, PageVersion
from plane.tests.factories import UserFactory, WorkspaceFactory


@pytest.fixture
def page(db):
    workspace = WorkspaceFactory()
    return Page.objects.create(
        workspace=workspace,
        owned_by=workspace.owner,
        name="Spec",
        description_html="<p>Second draft</p>",
        description_binary=b"yjs-state",
        description_json={"type": "doc", "content": [{"type": "paragraph"}]},
    )


def run(page, user, old_html="<p>First draft</p>"):
    track_page_version(
        page_id=str(page.id), existing_instance=json.dumps({"description_html": old_html}), user_id=str(user.id)
    )


@pytest.mark.unit
@pytest.mark.django_db
class TestTrackPageVersion:
    def test_saves_a_version_of_the_page(self, page):
        run(page, page.owned_by)

        version = PageVersion.objects.get(page=page)
        assert version.owned_by == page.owned_by
        assert version.description_html == "<p>Second draft</p>"
        assert version.description_json == {"type": "doc", "content": [{"type": "paragraph"}]}
        assert bytes(version.description_binary) == b"yjs-state"
        assert version.description_stripped == "Second draft"

    def test_updates_the_same_version_within_the_window(self, page):
        run(page, page.owned_by)
        page.description_html = "<p>Third draft</p>"
        page.description_json = {"type": "doc"}
        page.save()

        run(page, page.owned_by, old_html="<p>Second draft</p>")

        version = PageVersion.objects.get(page=page)
        assert (version.description_html, version.description_json) == ("<p>Third draft</p>", {"type": "doc"})

    def test_starts_a_new_version_for_another_user_or_after_the_window(self, page):
        run(page, page.owned_by)
        run(page, UserFactory())
        assert PageVersion.objects.filter(page=page).count() == 2

        PageVersion.objects.filter(page=page).update(
            last_saved_at=timezone.now() - timedelta(seconds=PAGE_VERSION_TASK_TIMEOUT + 1)
        )
        run(page, page.owned_by)
        assert PageVersion.objects.filter(page=page).count() == 3

    def test_skips_saves_that_leave_the_html_unchanged(self, page):
        run(page, page.owned_by, old_html=page.description_html)

        assert not PageVersion.objects.filter(page=page).exists()
