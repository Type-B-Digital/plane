# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from types import SimpleNamespace

import pytest

from plane.db.models import ProjectMember
from plane.tests.factories import ProjectFactory, UserFactory, WorkspaceFactory
from plane.typeb.tests.helpers import ADMIN, GUEST, MEMBER, client_for


@pytest.fixture
def setup(db):
    """A workspace with a project whose members hold every role, and a second project only the admin is in."""
    admin = UserFactory()
    workspace = WorkspaceFactory(owner=admin)
    project = ProjectFactory(workspace=workspace, identifier="PG")
    other_project = ProjectFactory(workspace=workspace, identifier="OT")
    users = {"admin": admin, "member": UserFactory(), "guest": UserFactory(), "other_member": UserFactory()}
    for name, role in (("admin", ADMIN), ("member", MEMBER), ("guest", GUEST), ("other_member", MEMBER)):
        ProjectMember.objects.create(project=project, workspace=workspace, member=users[name], role=role)
    ProjectMember.objects.create(project=other_project, workspace=workspace, member=admin, role=ADMIN)
    base = f"/api/v1/workspaces/{workspace.slug}/projects/{project.id}/pages/"
    return SimpleNamespace(
        workspace=workspace,
        project=project,
        other_project=other_project,
        users=users,
        clients={name: client_for(user) for name, user in users.items()},
        url=lambda page=None, suffix="": base + (f"{page.id}/" if page else "") + suffix,
    )
