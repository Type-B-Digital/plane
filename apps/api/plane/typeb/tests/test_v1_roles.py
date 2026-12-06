# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Role definitions in the v1 API, read-only, at the paths Plane's MCP server and SDK use."""

from uuid import uuid4

import pytest

from plane.db.models import WorkspaceMember
from plane.tests.factories import UserFactory
from plane.typeb.tests.helpers import ADMIN, GUEST, MEMBER, client_for

IDS = {
    ("workspace", "admin"): "62de00b4-4116-55ff-b0d4-947292d14c23",
    ("workspace", "member"): "27a7728a-33bf-524b-af1b-baabd1119bea",
    ("workspace", "guest"): "182556b3-d72d-553d-9ef3-6addd3f5c902",
    ("project", "admin"): "885ecdd4-e02f-53ae-bafd-882acd3aa212",
    ("project", "member"): "62b5b4bc-1975-5a07-aa3f-d0a8be07a011",
    ("project", "guest"): "f79380fc-de14-57f5-b6c3-f04d7d750de3",
}


@pytest.fixture
def members(setup):
    for name, role in (("admin", ADMIN), ("member", MEMBER), ("guest", GUEST), ("other_member", MEMBER)):
        WorkspaceMember.objects.create(workspace=setup.workspace, member=setup.users[name], role=role)


def url(setup, role_id=None):
    base = f"/api/v1/workspaces/{setup.workspace.slug}/roles/"
    return base + (f"{role_id}/" if role_id else "")


@pytest.mark.unit
@pytest.mark.django_db
class TestRoles:
    def test_lists_the_three_roles_in_each_namespace(self, setup, members):
        response = setup.clients["guest"].get(url(setup))

        assert response.status_code == 200
        body = response.json()
        assert (body["count"], body["next_page_results"]) == (6, False)
        assert isinstance(body["next_cursor"], str)
        roles = {(role["namespace"], role["slug"]): role for role in body["results"]}
        assert {key: role["id"] for key, role in roles.items()} == IDS
        assert [role["name"] for role in body["results"][:3]] == ["Admin", "Member", "Guest"]
        assert {role["level"] for role in body["results"]} == {ADMIN, MEMBER, GUEST}

    def test_counts_active_memberships(self, setup, members):
        WorkspaceMember.objects.filter(member=setup.users["other_member"]).update(is_active=False)

        roles = {
            (role["namespace"], role["slug"]): role["member_count"]
            for role in setup.clients["member"].get(url(setup)).json()["results"]
        }

        # Workspace: admin, member, guest (other_member is inactive). Project: the setup project's four members, and
        # the admin again in the other project.
        assert (roles[("workspace", "admin")], roles[("workspace", "member")], roles[("workspace", "guest")]) == (
            1,
            1,
            1,
        )
        assert (roles[("project", "admin")], roles[("project", "member")], roles[("project", "guest")]) == (2, 2, 1)

    def test_filters_by_namespace(self, setup, members):
        client = setup.clients["member"]

        project = client.get(url(setup), {"namespace": "project"}).json()["results"]

        assert {role["namespace"] for role in project} == {"project"}
        assert len(project) == 3
        assert client.get(url(setup), {"namespace": "team"}).status_code == 400

    def test_gets_one(self, setup, members):
        response = setup.clients["member"].get(url(setup, IDS[("project", "guest")]))

        assert response.status_code == 200
        assert (response.json()["slug"], response.json()["namespace"]) == ("guest", "project")
        assert setup.clients["member"].get(url(setup, uuid4())).status_code == 404

    def test_read_only(self, setup, members):
        client = setup.clients["admin"]

        assert client.post(url(setup), {"name": "Lead"}, format="json").status_code == 405
        assert client.patch(url(setup, IDS[("project", "guest")]), {"name": "x"}, format="json").status_code == 405

    def test_non_members_get_nothing(self, setup, members):
        assert client_for(UserFactory()).get(url(setup)).status_code == 403
