# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from types import SimpleNamespace

import pytest
from rest_framework.test import APIClient

from plane.db.models import ProjectMember, State, WorkspaceMember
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


def session_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def kinds(setup):
    """The test project with workspace memberships, a default state and session clients for the web app's API."""
    roles = {"admin": ADMIN, "member": MEMBER, "guest": GUEST, "other_member": MEMBER}
    for name, role in roles.items():
        WorkspaceMember.objects.create(workspace=setup.workspace, member=setup.users[name], role=role)
    for project in (setup.project, setup.other_project):
        State.objects.create(project=project, name="Backlog", color="#000", group="backlog", default=True)
    slug, project = setup.workspace.slug, setup.project
    v1 = f"/api/v1/workspaces/{slug}/projects/{project.id}/"
    app = f"/api/workspaces/{slug}/projects/{project.id}/"
    return SimpleNamespace(
        **vars(setup),
        app_clients={name: session_client(user) for name, user in setup.users.items()},
        v1=lambda path="", project=None: (
            v1 if project is None else f"/api/v1/workspaces/{slug}/projects/{project.id}/"
        )
        + path,
        app=lambda path="": app + path,
        slug=slug,
    )
