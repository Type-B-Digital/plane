# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Work item relations in the v1 API, at the paths and shapes Plane's MCP server and SDK use: dependencies, custom
relations and relation definitions, all stored in Plane's own issue_relations table."""

import json
from unittest import mock
from uuid import uuid4

import pytest
from django.utils import timezone

from plane.db.models import IssueRelation, WorkspaceMember
from plane.tests.factories import UserFactory
from plane.typeb.api.relations import DEFINITION_IDS
from plane.typeb.tests.helpers import ADMIN, GUEST, MEMBER, client_for, make_work_item

DEPENDENCY_KEYS = {"blocking", "blocked_by", "start_before", "start_after", "finish_before", "finish_after"}
CUSTOM_KEYS = {"relates to", "duplicate of", "implements", "implemented by"}
DEFINITION_ID = {definition["key"]: definition_id for definition_id, definition in DEFINITION_IDS.items()}


@pytest.fixture(autouse=True)
def activity():
    with mock.patch("plane.typeb.api.relations.issue_activity") as issue_activity:
        yield issue_activity.delay


def url(setup, work_item, kind="dependencies", related=None):
    base = (
        f"/api/v1/workspaces/{setup.workspace.slug}/projects/{work_item.project_id}/work-items/{work_item.id}/{kind}/"
    )
    return base + (f"{related.id}/" if related else "")


def ids(rows):
    return [row["id"] for row in rows]


def depend(setup, work_item, relation_type, *others, client="member"):
    body = {"relation_type": relation_type, "work_item_ids": [str(other.id) for other in others]}
    return setup.clients[client].post(url(setup, work_item), body, format="json")


def relate(setup, work_item, key, label, *others, client="member"):
    body = {
        "relation_definition_id": DEFINITION_ID[key],
        "relation_definition_type": label,
        "work_item_ids": [str(other.id) for other in others],
    }
    return setup.clients[client].post(url(setup, work_item, "work-item-relations"), body, format="json")


def stored(work_item, other):
    return list(
        IssueRelation.objects.filter(issue__in=[work_item, other], related_issue__in=[work_item, other]).values_list(
            "issue_id", "related_issue_id", "relation_type"
        )
    )


@pytest.mark.unit
@pytest.mark.django_db
class TestDependencies:
    def test_blocking_is_stored_as_the_other_being_blocked_by_this_one(self, setup, activity):
        member = setup.users["member"]
        first, second = make_work_item(setup, member), make_work_item(setup, member)

        response = depend(setup, first, "blocking", second)

        assert response.status_code == 201
        assert ids(response.json()) == [str(second.id)]
        assert response.json()[0]["relation_type"] == "blocking"
        assert stored(first, second) == [(second.id, first.id, "blocked_by")]
        relation = IssueRelation.objects.get(issue=second)
        assert (relation.project_id, relation.workspace_id, relation.created_by_id) == (
            setup.project.id,
            setup.workspace.id,
            member.id,
        )
        assert activity.call_count == 1
        call = activity.call_args.kwargs
        assert call["type"] == "issue_relation.activity.created"
        assert json.loads(call["requested_data"]) == {"relation_type": "blocking", "issues": [str(second.id)]}
        assert call["issue_id"] == str(first.id)

    @pytest.mark.parametrize(
        "relation_type,row,reverse",
        [
            ("blocked_by", "blocked_by", False),
            ("start_before", "start_before", False),
            ("start_after", "start_before", True),
            ("finish_before", "finish_before", False),
            ("finish_after", "finish_before", True),
        ],
    )
    def test_each_type_is_stored_the_way_plane_reads_it(self, setup, relation_type, row, reverse):
        first, second = make_work_item(setup, setup.users["member"]), make_work_item(setup, setup.users["member"])

        assert depend(setup, first, relation_type, second).status_code == 201

        expected = (second.id, first.id, row) if reverse else (first.id, second.id, row)
        assert stored(first, second) == [expected]

    def test_lists_from_both_sides(self, setup):
        member = setup.users["member"]
        first, second, third = (make_work_item(setup, member) for _ in range(3))
        depend(setup, first, "blocking", second)
        depend(setup, first, "start_after", third)
        client = setup.clients["member"]

        from_first = client.get(url(setup, first)).json()
        from_second = client.get(url(setup, second)).json()
        from_third = client.get(url(setup, third)).json()

        assert set(from_first) == DEPENDENCY_KEYS
        assert ids(from_first["blocking"]) == [str(second.id)]
        assert ids(from_first["start_after"]) == [str(third.id)]
        assert ids(from_second["blocked_by"]) == [str(first.id)]
        assert ids(from_third["start_before"]) == [str(first.id)]
        row = from_first["blocking"][0]
        assert row["relation_type"] == "blocking"
        assert row["sequence_id"] == second.sequence_id
        assert row["project_identifier"] == "PG"
        assert (row["label_ids"], row["assignee_ids"], row["is_epic"]) == ([], [], False)
        assert sum(len(items) for items in from_second.values()) == 1

    def test_adding_the_same_dependency_again_changes_nothing(self, setup, activity):
        first, second = make_work_item(setup, setup.users["member"]), make_work_item(setup, setup.users["member"])
        depend(setup, first, "blocking", second)
        activity.reset_mock()

        response = depend(setup, second, "blocked_by", first)

        assert response.status_code == 200
        assert ids(response.json()) == [str(first.id)]
        assert len(stored(first, second)) == 1
        activity.assert_not_called()

    def test_refuses_a_second_relation_between_the_same_work_items(self, setup):
        first, second = make_work_item(setup, setup.users["member"]), make_work_item(setup, setup.users["member"])
        third = make_work_item(setup, setup.users["member"])
        depend(setup, first, "blocking", second)

        response = depend(setup, first, "blocked_by", third, second)

        assert response.status_code == 409
        body = response.json()
        assert body["conflicts"] == [
            {"work_item_id": str(second.id), "identifier": f"PG-{second.sequence_id}", "relation_type": "blocking"}
        ]
        assert f'already "blocking" PG-{second.sequence_id}' in body["error"]
        assert stored(first, third) == []
        assert relate(setup, first, "relates_to", "relates to", second).status_code == 409

    def test_removes_a_dependency_from_either_side(self, setup, activity):
        first, second = make_work_item(setup, setup.users["member"]), make_work_item(setup, setup.users["member"])
        depend(setup, first, "blocking", second)
        activity.reset_mock()
        client = setup.clients["member"]

        response = client.delete(url(setup, second, related=first))

        assert response.status_code == 204
        assert stored(first, second) == []
        assert IssueRelation.all_objects.get(issue=second).deleted_at is not None
        call = activity.call_args.kwargs
        assert call["type"] == "issue_relation.activity.deleted"
        assert json.loads(call["requested_data"]) == {"related_issue": str(first.id), "relation_type": "blocked_by"}
        assert client.delete(url(setup, second, related=first)).status_code == 404
        assert depend(setup, first, "blocking", second).status_code == 201

    def test_removing_leaves_custom_relations_alone(self, setup):
        first, second = make_work_item(setup, setup.users["member"]), make_work_item(setup, setup.users["member"])
        relate(setup, first, "relates_to", "relates to", second)

        response = setup.clients["member"].delete(url(setup, first, related=second))

        assert response.status_code == 404
        assert len(stored(first, second)) == 1

    def test_rejects_bad_requests(self, setup):
        member = setup.users["member"]
        work_item, other = make_work_item(setup, member), make_work_item(setup, member)
        client = setup.clients["member"]

        assert depend(setup, work_item, "relates_to", other).status_code == 400
        assert depend(setup, work_item, "blocking").status_code == 400
        assert depend(setup, work_item, "blocking", work_item).status_code == 400
        response = client.post(
            url(setup, work_item), {"relation_type": "blocking", "work_item_ids": [str(uuid4())]}, format="json"
        )
        assert response.status_code == 400
        assert len(response.json()["work_item_ids"]) == 1
        assert IssueRelation.objects.count() == 0

    def test_only_open_work_items_can_be_related(self, setup):
        member = setup.users["member"]
        work_item = make_work_item(setup, member)
        archived = make_work_item(setup, member, archived_at=timezone.now())
        draft = make_work_item(setup, member, is_draft=True)

        assert depend(setup, work_item, "blocking", archived).status_code == 400
        assert depend(setup, work_item, "blocking", draft).status_code == 400
        assert depend(setup, archived, "blocking", work_item).status_code == 400
        assert IssueRelation.objects.count() == 0


@pytest.mark.unit
@pytest.mark.django_db
class TestCustomRelations:
    def test_relates_to_reads_the_same_from_both_sides(self, setup, activity):
        first, second = make_work_item(setup, setup.users["member"]), make_work_item(setup, setup.users["member"])

        response = relate(setup, first, "relates_to", "relates to", second)

        assert response.status_code == 201
        assert response.json()[0]["relation_type"] == "relates to"
        assert stored(first, second) == [(first.id, second.id, "relates_to")]
        client = setup.clients["member"]
        from_first = client.get(url(setup, first, "work-item-relations")).json()
        from_second = client.get(url(setup, second, "work-item-relations")).json()
        assert set(from_first) == CUSTOM_KEYS
        assert ids(from_first["relates to"]) == [str(second.id)]
        assert ids(from_second["relates to"]) == [str(first.id)]
        assert json.loads(activity.call_args.kwargs["requested_data"])["relation_type"] == "relates_to"
        assert relate(setup, second, "relates_to", "relates to", first).status_code == 200

    def test_implements_has_a_direction(self, setup, activity):
        first, second = make_work_item(setup, setup.users["member"]), make_work_item(setup, setup.users["member"])

        assert relate(setup, first, "implemented_by", "implements", second).status_code == 201

        assert stored(first, second) == [(second.id, first.id, "implemented_by")]
        client = setup.clients["member"]
        assert ids(client.get(url(setup, first, "work-item-relations")).json()["implements"]) == [str(second.id)]
        assert ids(client.get(url(setup, second, "work-item-relations")).json()["implemented by"]) == [str(first.id)]
        assert json.loads(activity.call_args.kwargs["requested_data"])["relation_type"] == "implements"
        assert relate(setup, first, "implemented_by", "implemented by", second).status_code == 409

    def test_duplicate_of(self, setup):
        first, second = make_work_item(setup, setup.users["member"]), make_work_item(setup, setup.users["member"])

        assert relate(setup, first, "duplicate", "Duplicate of", second).status_code == 201

        assert stored(first, second) == [(first.id, second.id, "duplicate")]

    def test_the_label_must_belong_to_the_definition(self, setup):
        first, second = make_work_item(setup, setup.users["member"]), make_work_item(setup, setup.users["member"])

        response = relate(setup, first, "relates_to", "implements", second)

        assert response.status_code == 400
        assert "relation_definition_type" in response.json()
        body = {
            "relation_definition_id": str(uuid4()),
            "relation_definition_type": "x",
            "work_item_ids": [str(second.id)],
        }
        response = setup.clients["member"].post(url(setup, first, "work-item-relations"), body, format="json")
        assert response.status_code == 400
        assert "relation_definition_id" in response.json()

    def test_removes_a_relation_and_records_it_from_this_side(self, setup, activity):
        first, second = make_work_item(setup, setup.users["member"]), make_work_item(setup, setup.users["member"])
        relate(setup, first, "implemented_by", "implements", second)
        depend(setup, first, "blocking", make_work_item(setup, setup.users["member"]))
        activity.reset_mock()

        response = setup.clients["member"].delete(url(setup, first, "work-item-relations", related=second))

        assert response.status_code == 204
        assert stored(first, second) == []
        assert json.loads(activity.call_args.kwargs["requested_data"]) == {
            "related_issue": str(second.id),
            "relation_type": "implements",
        }
        assert IssueRelation.objects.filter(relation_type="blocked_by").count() == 1


@pytest.mark.unit
@pytest.mark.django_db
class TestAccess:
    def test_guests_read_but_cannot_change_relations(self, setup):
        admin = setup.users["admin"]
        first, second = make_work_item(setup, admin), make_work_item(setup, admin)
        setup.project.guest_view_all_features = True
        setup.project.save()
        depend(setup, first, "blocking", second, client="admin")
        guest = setup.clients["guest"]

        assert ids(guest.get(url(setup, first)).json()["blocking"]) == [str(second.id)]
        assert depend(setup, first, "blocked_by", make_work_item(setup, admin), client="guest").status_code == 403
        assert guest.delete(url(setup, first, related=second)).status_code == 403

    def test_restricted_guests_see_relations_to_their_own_work_items_only(self, setup):
        guest, admin = setup.users["guest"], setup.users["admin"]
        setup.project.guest_view_all_features = False
        setup.project.save()
        own, others = make_work_item(setup, guest), make_work_item(setup, admin)
        mine_too = make_work_item(setup, guest)
        depend(setup, own, "blocking", others, mine_too, client="admin")
        client = setup.clients["guest"]

        assert ids(client.get(url(setup, own)).json()["blocking"]) == [str(mine_too.id)]
        assert client.get(url(setup, others)).status_code == 404

    def test_work_items_in_projects_the_user_is_not_in_stay_hidden(self, setup):
        admin = setup.users["admin"]
        work_item = make_work_item(setup, admin)
        elsewhere = make_work_item(setup, admin, project=setup.other_project)

        response = depend(setup, work_item, "blocking", elsewhere)

        assert response.status_code == 400
        assert response.json()["work_item_ids"] == [str(elsewhere.id)]
        assert depend(setup, work_item, "blocking", elsewhere, client="admin").status_code == 201
        assert setup.clients["member"].get(url(setup, work_item)).json()["blocking"] == []
        assert setup.clients["member"].delete(url(setup, work_item, related=elsewhere)).status_code == 404
        assert ids(setup.clients["admin"].get(url(setup, work_item)).json()["blocking"]) == [str(elsewhere.id)]

    def test_the_work_item_must_be_in_the_project(self, setup):
        admin = setup.users["admin"]
        elsewhere = make_work_item(setup, admin, project=setup.other_project)
        target = make_work_item(setup, admin)
        path = url(setup, elsewhere).replace(str(setup.other_project.id), str(setup.project.id))

        response = setup.clients["admin"].post(
            path, {"relation_type": "blocking", "work_item_ids": [str(target.id)]}, format="json"
        )

        assert response.status_code == 404
        assert IssueRelation.objects.count() == 0


@pytest.mark.unit
@pytest.mark.django_db
class TestDefinitions:
    @pytest.fixture(autouse=True)
    def workspace_members(self, setup):
        for name, role in (("admin", ADMIN), ("member", MEMBER), ("guest", GUEST), ("other_member", MEMBER)):
            WorkspaceMember.objects.create(workspace=setup.workspace, member=setup.users[name], role=role)

    def definitions_url(self, setup, definition_id=None):
        base = f"/api/v1/workspaces/{setup.workspace.slug}/work-item-relation-definitions/"
        return base + (f"{definition_id}/" if definition_id else "")

    def test_lists_the_built_in_definitions_on_one_page(self, setup):
        response = setup.clients["guest"].get(self.definitions_url(setup))

        assert response.status_code == 200
        body = response.json()
        assert (body["count"], body["total_results"], body["next_page_results"]) == (3, 3, False)
        assert isinstance(body["next_cursor"], str)
        rows = {row["name"]: row for row in body["results"]}
        assert set(rows) == {"Relates to", "Duplicate", "Implements"}
        assert (rows["Implements"]["outward"], rows["Implements"]["inward"]) == ("implements", "implemented by")
        assert rows["Relates to"]["id"] == DEFINITION_ID["relates_to"]
        assert all(row["is_default"] and row["is_active"] for row in rows.values())
        assert rows["Duplicate"]["workspace"] == str(setup.workspace.id)

    def test_filters(self, setup):
        client = setup.clients["member"]

        assert client.get(self.definitions_url(setup), {"is_default": "false"}).json()["results"] == []
        assert client.get(self.definitions_url(setup), {"is_active": "false"}).json()["results"] == []
        assert len(client.get(self.definitions_url(setup), {"is_active": "true"}).json()["results"]) == 3

    def test_ids_never_change(self):
        # Clients keep these ids, so they must stay the same in every workspace and release.
        assert DEFINITION_ID == {
            "relates_to": "4b4b192c-98e8-5bee-baf7-3d46f8634932",
            "duplicate": "924dca0d-aa5e-56ca-aa05-c1c3c316892f",
            "implemented_by": "fa6d007c-27f1-5b0b-aca2-efbcf4af0930",
        }

    def test_custom_definitions_cannot_be_added_or_changed(self, setup):
        client = setup.clients["admin"]

        created = client.post(self.definitions_url(setup), {"name": "Causes"}, format="json")
        changed = client.patch(self.definitions_url(setup, DEFINITION_ID["duplicate"]), {"name": "x"}, format="json")
        removed = client.delete(self.definitions_url(setup, DEFINITION_ID["duplicate"]))

        assert (created.status_code, changed.status_code, removed.status_code) == (400, 400, 400)
        assert "built-in relation types" in created.json()["error"]

    def test_non_members_get_nothing(self, setup):
        assert client_for(UserFactory()).get(self.definitions_url(setup)).status_code == 403
