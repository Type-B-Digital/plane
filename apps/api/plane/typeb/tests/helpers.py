# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Helpers shared by our v1 API tests. The `setup` fixture that uses them is in conftest.py."""

from uuid import uuid4

from rest_framework.test import APIClient

from plane.db.models import Issue, Page, ProjectPage
from plane.db.models.api import APIToken

ADMIN, MEMBER, GUEST = 20, 15, 5


def client_for(user):
    token = APIToken.objects.create(user=user, label="test", token=f"plane_api_{uuid4().hex}")
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=token.token)
    return client


def make_page(setup, owner, project=None, **fields):
    page = Page.objects.create(workspace=setup.workspace, owned_by=owner, **{"name": "Page", **fields})
    ProjectPage.objects.create(workspace=setup.workspace, project=project or setup.project, page=page)
    return page


def make_work_item(setup, creator, project=None, **fields):
    work_item = Issue.objects.create(
        workspace=setup.workspace, project=project or setup.project, **{"name": "Work item", **fields}
    )
    # save() sets created_by from the request's user, and there is no request here.
    Issue.objects.filter(pk=work_item.pk).update(created_by=creator)
    work_item.refresh_from_db()
    return work_item
