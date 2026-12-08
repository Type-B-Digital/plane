# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Time estimates: a project can estimate work items in time, whole minutes kept as text ("90" is 1h 30m).

Every write path takes whole minutes for a time estimate, and cycle and module analytics (progress, totals,
distributions and burn-down) sum time estimates as they sum points. Plane's v1 estimate routes, which the official MCP
server's project_estimate tool calls, are served with the app's rule: project members read, project admins write.
"""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import (
    Cycle,
    CycleIssue,
    Estimate,
    EstimatePoint,
    Module,
    ModuleIssue,
    State,
    WorkspaceMember,
)
from plane.typeb.estimates import TIME_ESTIMATE_ERROR, estimate_value_error, is_time_estimate
from plane.typeb.tests.helpers import ADMIN, MEMBER, make_work_item
from plane.utils.estimate import NON_NUMERIC_ESTIMATE_ERROR


@pytest.fixture
def no_celery():
    with patch("celery.app.task.Task.delay") as delay:
        delay.return_value = MagicMock(id="mock-task-id")
        yield delay


@pytest.fixture
def app(setup, no_celery):
    """Session clients for the web app's own API, which project settings and the cycle and module pages use."""
    clients = {}
    for name, role in (("admin", ADMIN), ("member", MEMBER)):
        WorkspaceMember.objects.get_or_create(
            workspace=setup.workspace, member=setup.users[name], defaults={"role": role}
        )
        clients[name] = APIClient()
        clients[name].force_authenticate(user=setup.users[name])
    base = f"/api/workspaces/{setup.workspace.slug}/projects/{setup.project.id}/"
    return SimpleNamespace(admin=clients["admin"], member=clients["member"], url=lambda path="": base + path)


def make_estimate(project, estimate_type, values, **fields):
    estimate = Estimate.objects.create(project=project, type=estimate_type, **{"name": f"E {estimate_type}", **fields})
    points = [
        EstimatePoint.objects.create(estimate=estimate, project=project, key=key, value=value)
        for key, value in enumerate(values, start=1)
    ]
    return estimate, points


def today():
    return str(timezone.now().date())


# The time values, as minutes
class TestValues:
    @pytest.mark.parametrize(
        "value, valid",
        [
            ("90", True),
            ("1", True),
            ("007", True),
            (90, True),
            ("0", False),
            ("1.5", False),
            ("1h", False),
            ("1:30", False),
            (" 90", False),
            ("", False),
            ("-30", False),
            ("1e3", False),
            ("٣", False),
        ],
    )
    def test_time_values_are_whole_minutes_above_zero(self, value, valid):
        assert is_time_estimate(value) is valid
        assert estimate_value_error("time", value) == (None if valid else TIME_ESTIMATE_ERROR)

    def test_points_and_categories_keep_their_rules(self):
        assert estimate_value_error("points", "1.5") is None
        assert estimate_value_error("points", "L") == NON_NUMERIC_ESTIMATE_ERROR
        assert estimate_value_error("categories", "1.5") is None
        assert estimate_value_error("categories", "L") is None


# Project settings, through the web app's API
@pytest.mark.django_db
class TestProjectSettings:
    @pytest.mark.parametrize(
        "value, expected",
        [("90", status.HTTP_200_OK), ("1.5", status.HTTP_400_BAD_REQUEST), ("1h", status.HTTP_400_BAD_REQUEST)],
    )
    def test_creating_a_time_estimate_takes_whole_minutes(self, setup, app, value, expected):
        payload = {
            "estimate": {"name": "Time", "type": "time", "last_used": True},
            "estimate_points": [{"key": 1, "value": "60"}, {"key": 2, "value": value}],
        }

        response = app.admin.post(app.url("estimates/"), payload, format="json")

        assert response.status_code == expected
        estimates = Estimate.objects.filter(project=setup.project)
        if expected == status.HTTP_200_OK:
            assert response.data["type"] == "time"
            assert sorted(point["value"] for point in response.data["points"]) == ["60", "90"]
            assert list(estimates.values_list("type", flat=True)) == ["time"]
        else:
            # a rejected request leaves no estimate behind
            assert not estimates.exists()
            assert not EstimatePoint.objects.filter(project=setup.project).exists()

    @pytest.mark.parametrize(
        "value, expected",
        [("45", status.HTTP_200_OK), ("1.5", status.HTTP_400_BAD_REQUEST), ("0", status.HTTP_400_BAD_REQUEST)],
    )
    def test_adding_and_changing_a_value_takes_whole_minutes(self, setup, app, value, expected):
        estimate, (point,) = make_estimate(setup.project, "time", ["60"])
        url = app.url(f"estimates/{estimate.id}/estimate-points/")

        assert app.admin.post(url, {"key": 2, "value": value}, format="json").status_code == expected
        assert app.admin.patch(f"{url}{point.id}/", {"value": value}, format="json").status_code == expected

        values = set(EstimatePoint.objects.filter(estimate=estimate).values_list("value", flat=True))
        assert values == ({value} if expected == status.HTTP_200_OK else {"60"})

    def test_switching_to_time_needs_every_value_in_minutes(self, setup, app):
        estimate, (one, two) = make_estimate(setup.project, "points", ["1", "2.5"])
        url = app.url(f"estimates/{estimate.id}/")

        # "2.5" isn't in the payload, and it isn't a whole number of minutes
        payload = {"estimate": {"type": "time"}, "estimate_points": [{"id": str(one.id), "value": "60"}]}
        assert app.admin.patch(url, payload, format="json").status_code == status.HTTP_400_BAD_REQUEST
        estimate.refresh_from_db()
        one.refresh_from_db()
        assert (estimate.type, one.value) == ("points", "1")

        payload["estimate_points"].append({"id": str(two.id), "value": "150"})
        assert app.admin.patch(url, payload, format="json").status_code == status.HTTP_200_OK
        estimate.refresh_from_db()
        assert estimate.type == "time"
        assert set(estimate.points.values_list("value", flat=True)) == {"60", "150"}


# Cycle and module analytics
def plan(setup, estimate_type):
    """A cycle and a module holding the same five work items, estimated in estimate_type:

    backlog 60, started 120, done 240, done 30, and one in the backlog without an estimate. That's 450 in all, 270 done
    today and 180 left. For a time estimate these are minutes: 7h 30m, 4h 30m and 3h.
    """
    estimate, points = make_estimate(setup.project, estimate_type, ["30", "60", "120", "240"], last_used=True)
    setup.project.estimate = estimate
    setup.project.save()
    point = {p.value: p for p in points}
    states = {
        group: State.objects.create(
            name=group, group=group, color="#000000", project=setup.project, workspace=setup.workspace
        )
        for group in ("backlog", "started", "completed")
    }
    now = timezone.now()
    cycle = Cycle.objects.create(
        name="Cycle",
        project=setup.project,
        workspace=setup.workspace,
        owned_by=setup.users["admin"],
        start_date=now - timedelta(days=1),
        end_date=now + timedelta(days=1),
    )
    module = Module.objects.create(
        name="Module",
        project=setup.project,
        workspace=setup.workspace,
        start_date=(now - timedelta(days=1)).date(),
        target_date=(now + timedelta(days=1)).date(),
    )
    work_items = [("backlog", "60"), ("started", "120"), ("completed", "240"), ("completed", "30"), ("backlog", None)]
    for group, value in work_items:
        work_item = make_work_item(setup, setup.users["admin"], state=states[group], estimate_point=point.get(value))
        CycleIssue.objects.create(issue=work_item, cycle=cycle, project=setup.project, workspace=setup.workspace)
        ModuleIssue.objects.create(issue=work_item, module=module, project=setup.project, workspace=setup.workspace)
    return SimpleNamespace(cycle=cycle, module=module)


TOTALS = {
    "total_estimate_points": 450,
    "completed_estimate_points": 270,
    "backlog_estimate_points": 60,
    "started_estimate_points": 120,
    "unstarted_estimate_points": 0,
    "cancelled_estimate_points": 0,
}
NO_TOTALS = dict.fromkeys(TOTALS, 0)


def totals(data):
    return {key: data[key] for key in TOTALS}


def distribution(rows):
    """(total, completed, pending) per row; the work items have no assignee or label, so there's one row."""
    return [(row["total_estimates"], row["completed_estimates"], row["pending_estimates"]) for row in rows]


@pytest.mark.django_db
class TestAnalytics:
    # Points are counted as before, time now too, and categories still not: they aren't numbers.
    @pytest.mark.parametrize(
        "estimate_type, expected", [("time", TOTALS), ("points", TOTALS), ("categories", NO_TOTALS)]
    )
    def test_cycle_progress(self, setup, app, estimate_type, expected):
        cycle = plan(setup, estimate_type).cycle

        response = app.member.get(app.url(f"cycles/{cycle.id}/progress/"))

        assert response.status_code == status.HTTP_200_OK
        assert totals(response.data) == expected

    def test_cycle_burn_down_and_distribution(self, setup, app):
        cycle = plan(setup, "time").cycle

        response = app.member.get(app.url(f"cycles/{cycle.id}/analytics/?type=points"))

        assert response.status_code == status.HTTP_200_OK
        assert distribution(response.data["assignees"]) == [(450, 270, 180)]
        assert distribution(response.data["labels"]) == [(450, 270, 180)]
        assert response.data["completion_chart"][today()] == 180

    @pytest.mark.parametrize("estimate_type, expected", [("time", TOTALS), ("categories", NO_TOTALS)])
    def test_module_totals_burn_down_and_distribution(self, setup, app, estimate_type, expected):
        module = plan(setup, estimate_type).module

        response = app.member.get(app.url(f"modules/{module.id}/"))

        assert response.status_code == status.HTTP_200_OK
        assert totals(response.data) == expected
        if estimate_type == "time":
            estimates = response.data["estimate_distribution"]
            assert distribution(estimates["assignees"]) == [(450, 270, 180)]
            assert estimates["completion_chart"][today()] == 180
        else:
            assert response.data["estimate_distribution"] == {}

    def test_archived_cycle_and_module(self, setup, app):
        planned = plan(setup, "time")
        for model, entity in ((Cycle, planned.cycle), (Module, planned.module)):
            model.objects.filter(pk=entity.pk).update(archived_at=timezone.now())

        cycle = app.member.get(app.url(f"archived-cycles/{planned.cycle.id}/"))
        module = app.member.get(app.url(f"archived-modules/{planned.module.id}/"))

        assert (cycle.status_code, module.status_code) == (status.HTTP_200_OK, status.HTTP_200_OK)
        for data in (cycle.data, module.data):
            assert (data["total_estimate_points"], data["completed_estimate_points"]) == (450, 270)
            assert distribution(data["estimate_distribution"]["assignees"]) == [(450, 270, 180)]
            assert data["estimate_distribution"]["completion_chart"][today()] == 180

    def test_transferring_work_items_keeps_the_time_totals_in_the_snapshot(self, setup, app):
        cycle = plan(setup, "time").cycle
        now = timezone.now()
        next_cycle = Cycle.objects.create(
            name="Next",
            project=setup.project,
            workspace=setup.workspace,
            owned_by=setup.users["admin"],
            start_date=now + timedelta(days=2),
            end_date=now + timedelta(days=9),
        )

        response = app.member.post(
            app.url(f"cycles/{cycle.id}/transfer-issues/"), {"new_cycle_id": str(next_cycle.id)}, format="json"
        )

        assert response.status_code == status.HTTP_200_OK
        cycle.refresh_from_db()
        estimates = cycle.progress_snapshot["estimate_distribution"]
        assert distribution(estimates["assignees"]) == [(450, 270, 180)]
        assert estimates["completion_chart"][today()] == 180


# Plane's v1 estimate routes, for the official MCP server's project_estimate tool
@pytest.mark.django_db
class TestV1Estimates:
    def url(self, setup, estimate=None, point=None):
        url = f"/api/v1/workspaces/{setup.workspace.slug}/projects/{setup.project.id}/estimates/"
        if estimate:
            url += f"{estimate if isinstance(estimate, str) else estimate.id}/estimate-points/"
        if point:
            url += f"{point.id}/"
        return url

    def test_members_and_guests_read_the_estimate_the_project_uses(self, setup):
        # Plane's own view takes the first estimate by name, which here is the archived one.
        make_estimate(setup.project, "points", ["1", "2"], name="Archived points")
        current, _ = make_estimate(setup.project, "time", ["60", "90"], name="Time", last_used=True)
        setup.project.estimate = current
        setup.project.save()

        for name in ("member", "guest"):
            client = setup.clients[name]
            response = client.get(self.url(setup))
            assert response.status_code == status.HTTP_200_OK
            assert (str(response.data["id"]), response.data["type"]) == (str(current.id), "time")

            response = client.get(self.url(setup, current))
            assert response.status_code == status.HTTP_200_OK
            assert sorted(point["value"] for point in response.data) == ["60", "90"]

    def test_only_project_admins_change_it(self, setup, no_celery):
        estimate, (point,) = make_estimate(setup.project, "time", ["60"])

        for name in ("member", "guest"):
            client = setup.clients[name]
            assert client.post(self.url(setup), {"name": "New", "type": "time"}, format="json").status_code == 403
            assert client.patch(self.url(setup), {"name": "Renamed"}, format="json").status_code == 403
            assert client.delete(self.url(setup)).status_code == 403
            points = self.url(setup, estimate)
            assert client.post(points, [{"key": 2, "value": "90"}], format="json").status_code == 403
            assert client.patch(self.url(setup, estimate, point), {"value": "90"}, format="json").status_code == 403
            assert client.delete(self.url(setup, estimate, point)).status_code == 403

        estimate.refresh_from_db()
        assert estimate.name == "E time"
        assert list(EstimatePoint.objects.filter(project=setup.project).values_list("value", flat=True)) == ["60"]

        admin = setup.clients["admin"]
        response = admin.patch(self.url(setup), {"name": "Hours"}, format="json")
        assert response.status_code == status.HTTP_200_OK
        # Renaming keeps the type: the serializer's default type doesn't apply to a partial update
        assert response.data["type"] == "time"
        estimate.refresh_from_db()
        assert (estimate.name, estimate.type) == ("Hours", "time")
        response = admin.post(self.url(setup, estimate), [{"key": 2, "value": "90"}], format="json")
        assert response.status_code == status.HTTP_201_CREATED
        assert (
            admin.patch(self.url(setup, estimate, point), {"value": "45"}, format="json").status_code
            == status.HTTP_200_OK
        )
        assert admin.delete(self.url(setup, estimate, point)).status_code == status.HTTP_204_NO_CONTENT
        assert admin.delete(self.url(setup)).status_code == status.HTTP_204_NO_CONTENT
        assert not Estimate.objects.filter(project=setup.project).exists()

    def test_workspace_admins_in_the_project_change_it_too(self, setup):
        make_estimate(setup.project, "time", ["60"])
        WorkspaceMember.objects.update_or_create(
            workspace=setup.workspace, member=setup.users["member"], defaults={"role": ADMIN}
        )

        response = setup.clients["member"].patch(self.url(setup), {"name": "Hours"}, format="json")

        assert response.status_code == status.HTTP_200_OK

    def test_admins_create_a_time_estimate_in_minutes(self, setup):
        admin = setup.clients["admin"]

        # The v1 API takes categories, points and time, although Plane's model choices list only the first two
        assert [value for value, _ in Estimate._meta.get_field("type").choices] == ["categories", "points"]
        assert admin.post(self.url(setup), {"name": "Time", "type": "hours"}, format="json").status_code == 400
        response = admin.post(self.url(setup), {"name": "Time", "type": "time"}, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["type"] == "time"
        estimate = str(response.data["id"])

        rejected = [{"key": 1, "value": "60"}, {"key": 2, "value": "1.5"}]
        assert admin.post(self.url(setup, estimate), rejected, format="json").status_code == 400
        assert not EstimatePoint.objects.filter(estimate_id=estimate).exists()

        accepted = [{"key": 1, "value": "60"}, {"key": 2, "value": "90"}]
        response = admin.post(self.url(setup, estimate), accepted, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        point = EstimatePoint.objects.get(estimate_id=estimate, value="90")
        assert admin.patch(self.url(setup, estimate, point), {"value": "1h"}, format="json").status_code == 400
