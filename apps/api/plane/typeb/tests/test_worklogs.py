# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Work logs in the v1 API, at the paths and in the shapes Plane's MCP server and SDK use, and the WorkLog model."""

from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from unittest import mock

import pytest
from django.utils import timezone

from plane.bgtasks.deletion_task import soft_delete_related_objects
from plane.db.models import Project
from plane.typeb.models import WorkLog
from plane.typeb.tests.helpers import make_work_item

V1_FIELDS = {
    "id",
    "duration",
    "description",
    "logged_at",
    "logged_by",
    "issue_id",
    "project_id",
    "workspace_id",
    "created_at",
    "updated_at",
    "created_by",
    "updated_by",
}


@pytest.fixture(autouse=True)
def no_celery():
    with mock.patch("celery.app.task.Task.delay"):
        yield


@pytest.fixture
def tracked(setup):
    """The setup project with time tracking on."""
    Project.objects.filter(pk=setup.project.pk).update(is_time_tracking_enabled=True)
    return setup


def url(setup, work_item, work_log=None, segment="work-items"):
    base = (
        f"/api/v1/workspaces/{setup.workspace.slug}/projects/{work_item.project_id}/{segment}/{work_item.id}/worklogs/"
    )
    return base + (f"{work_log.id}/" if work_log else "")


def totals_url(setup, project=None):
    return f"/api/v1/workspaces/{setup.workspace.slug}/projects/{(project or setup.project).id}/total-worklogs/"


def log(setup, work_item, user, duration=30, **fields):
    return WorkLog.objects.create(
        issue=work_item, project=work_item.project, logged_by=user, duration=duration, **fields
    )


@pytest.mark.unit
@pytest.mark.django_db
class TestModel:
    def test_defaults_to_today_and_no_description(self, tracked):
        work_log = log(tracked, make_work_item(tracked, tracked.users["admin"]), tracked.users["member"])

        assert work_log.logged_at == timezone.localdate()
        assert work_log.description == ""
        assert work_log.workspace_id == tracked.workspace.id

    def test_deleting_is_soft(self, tracked):
        work_log = log(tracked, make_work_item(tracked, tracked.users["admin"]), tracked.users["member"])

        work_log.delete()

        assert not WorkLog.objects.filter(pk=work_log.pk).exists()
        assert WorkLog.all_objects.get(pk=work_log.pk).deleted_at is not None

    def test_deleting_the_work_item_deletes_its_logs(self, tracked):
        work_item = make_work_item(tracked, tracked.users["admin"])
        work_log = log(tracked, work_item, tracked.users["member"])

        work_item.delete()
        soft_delete_related_objects("db", "issue", work_item.pk)

        assert not WorkLog.objects.filter(pk=work_log.pk).exists()


@pytest.mark.unit
@pytest.mark.django_db
class TestLogTime:
    def test_logs_time_as_the_caller(self, tracked):
        member = tracked.users["member"]
        work_item = make_work_item(tracked, tracked.users["admin"])

        response = tracked.clients["member"].post(
            url(tracked, work_item),
            # Plane's docs list created_by too; a log is always the caller's own.
            {"duration": 90, "description": " Wrote the spec ", "created_by": str(tracked.users["admin"].id)},
            format="json",
        )

        assert response.status_code == 201
        body = response.json()
        assert set(body) == V1_FIELDS
        stored = WorkLog.objects.get(pk=body["id"])
        assert (stored.duration, stored.description, stored.logged_by_id) == (90, "Wrote the spec", member.id)
        assert (body["duration"], body["logged_by"], body["issue_id"]) == (90, str(member.id), str(work_item.id))
        assert (body["project_id"], body["workspace_id"]) == (str(tracked.project.id), str(tracked.workspace.id))
        assert body["logged_at"] == timezone.localdate().isoformat()

    def test_logs_time_for_an_earlier_day(self, tracked):
        work_item = make_work_item(tracked, tracked.users["admin"])
        day = timezone.localdate() - timedelta(days=3)

        response = tracked.clients["admin"].post(
            url(tracked, work_item), {"duration": 15, "logged_at": day.isoformat()}, format="json"
        )

        assert response.status_code == 201
        assert WorkLog.objects.get(pk=response.json()["id"]).logged_at == day

    @pytest.mark.parametrize(
        "payload",
        [
            {},
            {"duration": 0},
            {"duration": -5},
            {"duration": 7 * 24 * 60 + 1},
            {"duration": "an hour"},
            {"duration": 30, "logged_at": "yesterday"},
        ],
    )
    def test_refuses_invalid_input(self, tracked, payload):
        work_item = make_work_item(tracked, tracked.users["admin"])

        response = tracked.clients["member"].post(url(tracked, work_item), payload, format="json")

        assert response.status_code == 400
        assert not WorkLog.objects.exists()

    @pytest.mark.parametrize(("day", "status"), [("2026-12-08", 201), ("2026-12-09", 400)])
    def test_takes_the_persons_today_even_where_their_profile_is_a_day_behind(self, tracked, day, status):
        # 20:00 UTC on 7 December: already 8 December in Colombo (UTC+5:30), and in Kiribati (UTC+14) until 10:00.
        # The member's profile is on UTC, so the server's own "today" for them is still the 7th.
        work_item = make_work_item(tracked, tracked.users["admin"])
        evening = datetime(2026, 12, 7, 20, 0, tzinfo=dt_timezone.utc)

        with mock.patch("plane.typeb.worklogs.timezone.now", return_value=evening):
            response = tracked.clients["member"].post(
                url(tracked, work_item), {"duration": 30, "logged_at": day}, format="json"
            )

        assert response.status_code == status
        if status == 400:
            assert "logged_at" in response.json()

    def test_guests_cannot_log_time(self, tracked):
        Project.objects.filter(pk=tracked.project.pk).update(guest_view_all_features=True)
        work_item = make_work_item(tracked, tracked.users["admin"])

        response = tracked.clients["guest"].post(url(tracked, work_item), {"duration": 30}, format="json")

        assert response.status_code == 403
        assert "Guests can't log time" in response.json()["error"]

    def test_the_older_issues_path_works_too(self, tracked):
        work_item = make_work_item(tracked, tracked.users["admin"])

        created = tracked.clients["member"].post(
            url(tracked, work_item, segment="issues"), {"duration": 30}, format="json"
        )
        listed = tracked.clients["member"].get(url(tracked, work_item, segment="issues"))

        assert created.status_code == 201
        assert [row["id"] for row in listed.json()] == [created.json()["id"]]

    def test_a_work_item_in_another_project_is_not_found(self, tracked):
        Project.objects.filter(pk=tracked.other_project.pk).update(is_time_tracking_enabled=True)
        elsewhere = make_work_item(tracked, tracked.users["admin"], project=tracked.other_project)
        wrong_path = url(tracked, elsewhere).replace(str(tracked.other_project.id), str(tracked.project.id))

        response = tracked.clients["admin"].post(wrong_path, {"duration": 30}, format="json")

        assert response.status_code == 404

    def test_people_outside_the_project_are_refused(self, tracked):
        work_item = make_work_item(tracked, tracked.users["admin"], project=tracked.other_project)
        Project.objects.filter(pk=tracked.other_project.pk).update(is_time_tracking_enabled=True)

        response = tracked.clients["member"].post(url(tracked, work_item), {"duration": 30}, format="json")

        assert response.status_code == 403


@pytest.mark.unit
@pytest.mark.django_db
class TestList:
    def test_lists_everyones_logs_newest_day_first_as_a_plain_array(self, tracked):
        work_item = make_work_item(tracked, tracked.users["admin"])
        today = timezone.localdate()
        older = log(tracked, work_item, tracked.users["admin"], logged_at=today - timedelta(days=2))
        newer = log(tracked, work_item, tracked.users["other_member"], logged_at=today)
        log(tracked, make_work_item(tracked, tracked.users["admin"]), tracked.users["member"])
        log(tracked, work_item, tracked.users["member"]).delete()

        response = tracked.clients["member"].get(url(tracked, work_item))

        assert response.status_code == 200
        assert isinstance(response.json(), list)
        assert [row["id"] for row in response.json()] == [str(newer.id), str(older.id)]
        assert set(response.json()[0]) == V1_FIELDS

    def test_gets_one_log(self, tracked):
        work_item = make_work_item(tracked, tracked.users["admin"])
        work_log = log(tracked, work_item, tracked.users["admin"], description="Review")

        response = tracked.clients["member"].get(url(tracked, work_item, work_log))

        assert response.status_code == 200
        assert response.json()["description"] == "Review"

    def test_a_log_on_another_work_item_is_not_found(self, tracked):
        work_item = make_work_item(tracked, tracked.users["admin"])
        other = log(tracked, make_work_item(tracked, tracked.users["admin"]), tracked.users["admin"])

        response = tracked.clients["admin"].get(url(tracked, work_item, other))

        assert response.status_code == 404

    def test_a_restricted_guest_sees_only_logs_on_their_own_work_items(self, tracked):
        guest = tracked.users["guest"]
        theirs = make_work_item(tracked, guest)
        log(tracked, theirs, tracked.users["member"])
        someone_elses = make_work_item(tracked, tracked.users["admin"])
        log(tracked, someone_elses, tracked.users["member"])

        assert len(tracked.clients["guest"].get(url(tracked, theirs)).json()) == 1
        assert tracked.clients["guest"].get(url(tracked, someone_elses)).status_code == 404


@pytest.mark.unit
@pytest.mark.django_db
class TestChange:
    def test_people_change_their_own_logs(self, tracked):
        work_item = make_work_item(tracked, tracked.users["admin"])
        work_log = log(tracked, work_item, tracked.users["member"], duration=30)
        yesterday = timezone.localdate() - timedelta(days=1)

        response = tracked.clients["member"].patch(
            url(tracked, work_item, work_log),
            {"duration": 45, "description": "Longer", "logged_at": yesterday.isoformat()},
            format="json",
        )

        assert response.status_code == 200
        work_log.refresh_from_db()
        assert (work_log.duration, work_log.description, work_log.logged_at) == (45, "Longer", yesterday)
        assert work_log.logged_by_id == tracked.users["member"].id
        assert response.json()["duration"] == 45

    def test_an_update_keeps_what_it_leaves_out(self, tracked):
        work_item = make_work_item(tracked, tracked.users["admin"])
        work_log = log(tracked, work_item, tracked.users["member"], duration=30, description="Kept")

        response = tracked.clients["member"].patch(url(tracked, work_item, work_log), {"duration": 60}, format="json")

        assert response.status_code == 200
        work_log.refresh_from_db()
        assert (work_log.duration, work_log.description) == (60, "Kept")

    def test_an_update_is_validated(self, tracked):
        work_item = make_work_item(tracked, tracked.users["admin"])
        work_log = log(tracked, work_item, tracked.users["member"], duration=30)

        response = tracked.clients["member"].patch(url(tracked, work_item, work_log), {"duration": 0}, format="json")

        assert response.status_code == 400
        work_log.refresh_from_db()
        assert work_log.duration == 30

    def test_members_cannot_change_or_delete_someone_elses_logs(self, tracked):
        work_item = make_work_item(tracked, tracked.users["admin"])
        work_log = log(tracked, work_item, tracked.users["other_member"], duration=30)
        client = tracked.clients["member"]

        changed = client.patch(url(tracked, work_item, work_log), {"duration": 1}, format="json")
        deleted = client.delete(url(tracked, work_item, work_log))

        assert (changed.status_code, deleted.status_code) == (403, 403)
        assert "your own work logs" in changed.json()["error"]
        work_log.refresh_from_db()
        assert (work_log.duration, work_log.deleted_at) == (30, None)

    def test_project_admins_change_and_delete_anyones_logs(self, tracked):
        work_item = make_work_item(tracked, tracked.users["admin"])
        work_log = log(tracked, work_item, tracked.users["member"], duration=30)
        client = tracked.clients["admin"]

        changed = client.patch(url(tracked, work_item, work_log), {"duration": 20}, format="json")
        deleted = client.delete(url(tracked, work_item, work_log))

        assert (changed.status_code, deleted.status_code) == (200, 204)
        assert not WorkLog.objects.filter(pk=work_log.pk).exists()
        # An admin's change keeps the log the member's.
        assert WorkLog.all_objects.get(pk=work_log.pk).logged_by_id == tracked.users["member"].id

    def test_people_delete_their_own_logs(self, tracked):
        work_item = make_work_item(tracked, tracked.users["admin"])
        work_log = log(tracked, work_item, tracked.users["member"])

        response = tracked.clients["member"].delete(url(tracked, work_item, work_log))

        assert response.status_code == 204
        assert not WorkLog.objects.filter(pk=work_log.pk).exists()

    def test_a_guest_cannot_change_a_log_they_made_as_a_member(self, tracked):
        guest = tracked.users["guest"]
        work_item = make_work_item(tracked, guest)
        work_log = log(tracked, work_item, guest, duration=30)

        response = tracked.clients["guest"].patch(url(tracked, work_item, work_log), {"duration": 1}, format="json")

        assert response.status_code == 403


@pytest.mark.unit
@pytest.mark.django_db
class TestToggle:
    def test_every_endpoint_refuses_while_time_tracking_is_off(self, setup):
        work_item = make_work_item(setup, setup.users["admin"])
        work_log = log(setup, work_item, setup.users["admin"])
        client = setup.clients["admin"]

        responses = [
            client.get(url(setup, work_item)),
            client.post(url(setup, work_item), {"duration": 30}, format="json"),
            client.get(url(setup, work_item, work_log)),
            client.patch(url(setup, work_item, work_log), {"duration": 5}, format="json"),
            client.delete(url(setup, work_item, work_log)),
            client.get(totals_url(setup)),
        ]

        assert [response.status_code for response in responses] == [400] * 6
        # The MCP smoke test skips, rather than fails, on this wording.
        assert all("not enabled for this project" in response.json()["error"] for response in responses)
        work_log.refresh_from_db()
        assert (work_log.duration, work_log.deleted_at) == (30, None)

    def test_turning_it_on_brings_back_the_logs_made_before(self, setup):
        work_item = make_work_item(setup, setup.users["admin"])
        log(setup, work_item, setup.users["admin"])

        Project.objects.filter(pk=setup.project.pk).update(is_time_tracking_enabled=True)

        assert len(setup.clients["member"].get(url(setup, work_item)).json()) == 1

    def test_an_archived_project_is_not_found(self, tracked):
        work_item = make_work_item(tracked, tracked.users["admin"])
        Project.objects.filter(pk=tracked.project.pk).update(archived_at=timezone.now())

        assert tracked.clients["admin"].get(url(tracked, work_item)).status_code == 404


@pytest.mark.unit
@pytest.mark.django_db
class TestTotals:
    def test_totals_each_work_item_most_time_first(self, tracked):
        first = make_work_item(tracked, tracked.users["admin"])
        second = make_work_item(tracked, tracked.users["admin"])
        log(tracked, first, tracked.users["admin"], duration=30)
        log(tracked, first, tracked.users["member"], duration=15)
        log(tracked, second, tracked.users["member"], duration=60)
        log(tracked, second, tracked.users["member"], duration=600).delete()
        Project.objects.filter(pk=tracked.other_project.pk).update(is_time_tracking_enabled=True)
        log(
            tracked,
            make_work_item(tracked, tracked.users["admin"], project=tracked.other_project),
            tracked.users["admin"],
        )

        response = tracked.clients["member"].get(totals_url(tracked))

        assert response.status_code == 200
        assert response.json() == [
            {"issue_id": str(second.id), "duration": 60},
            {"issue_id": str(first.id), "duration": 45},
        ]

    def test_totals_a_range_of_days(self, tracked):
        work_item = make_work_item(tracked, tracked.users["admin"])
        today = timezone.localdate()
        log(tracked, work_item, tracked.users["admin"], duration=10, logged_at=today - timedelta(days=10))
        log(tracked, work_item, tracked.users["admin"], duration=20, logged_at=today - timedelta(days=5))
        log(tracked, work_item, tracked.users["admin"], duration=40, logged_at=today)
        start, end = (today - timedelta(days=6)).isoformat(), (today - timedelta(days=1)).isoformat()

        response = tracked.clients["admin"].get(totals_url(tracked), {"logged_at__gte": start, "logged_at__lte": end})

        assert response.json() == [{"issue_id": str(work_item.id), "duration": 20}]

    @pytest.mark.parametrize(
        "params", [{"logged_at__gte": "last week"}, {"logged_at__gte": "2026-02-02", "logged_at__lte": "2026-02-01"}]
    )
    def test_refuses_a_bad_range(self, tracked, params):
        assert tracked.clients["admin"].get(totals_url(tracked), params).status_code == 400

    def test_a_restricted_guest_totals_only_their_own_work_items(self, tracked):
        guest = tracked.users["guest"]
        theirs = make_work_item(tracked, guest)
        log(tracked, theirs, tracked.users["member"], duration=25)
        log(tracked, make_work_item(tracked, tracked.users["admin"]), tracked.users["member"], duration=99)

        response = tracked.clients["guest"].get(totals_url(tracked))

        assert response.json() == [{"issue_id": str(theirs.id), "duration": 25}]
