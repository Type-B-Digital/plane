# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Intake triage in the v1 API: PATCH intake-issues/<work item id>/status/, the path Plane's MCP server and SDK use."""

from datetime import timedelta
from types import SimpleNamespace
from unittest import mock
from uuid import uuid4

import pytest
from django.utils import timezone

from plane.db.models import Intake, IntakeIssue, State, WorkspaceMember
from plane.tests.factories import UserFactory
from plane.typeb.tests.helpers import ADMIN, MEMBER, client_for, make_work_item


@pytest.fixture(autouse=True)
def no_celery():
    with mock.patch("celery.app.task.Task.delay") as delay:
        yield delay


@pytest.fixture
def intake(setup):
    """Intake switched on for the test project, a triage state and a default state, and a way to submit requests."""
    project, workspace = setup.project, setup.workspace
    project.intake_view = True
    project.save()
    backlog = State.objects.create(
        project=project, workspace=workspace, name="Backlog", group="backlog", color="#000", default=True
    )
    triage = State.objects.create(project=project, workspace=workspace, name="Triage", group="triage", color="#000")
    box = Intake.objects.create(name="Intake", project=project, workspace=workspace, is_default=True)

    def submit(name="Request"):
        work_item = make_work_item(setup, setup.users["guest"], name=name, state=triage)
        IntakeIssue.objects.create(intake=box, issue=work_item, project=project, workspace=workspace)
        return work_item

    return SimpleNamespace(backlog=backlog, triage=triage, submit=submit)


def url(setup, work_item):
    return f"/api/v1/workspaces/{setup.workspace.slug}/projects/{setup.project.id}/intake-issues/{work_item.id}/status/"


def decide(setup, work_item, client="admin", **body):
    return setup.clients[client].patch(url(setup, work_item), body, format="json")


def intake_issue(work_item):
    return IntakeIssue.objects.get(issue=work_item)


@pytest.mark.unit
@pytest.mark.django_db
class TestDecisions:
    def test_accepting_moves_the_work_item_into_the_default_state(self, setup, intake, no_celery):
        work_item = intake.submit()

        response = decide(setup, work_item, status=1)

        assert response.status_code == 200
        assert response.json()["status"] == 1
        assert intake_issue(work_item).status == 1
        work_item.refresh_from_db()
        assert work_item.state_id == intake.backlog.id
        assert any(call.kwargs.get("type") == "intake.activity.created" for call in no_celery.call_args_list)

    def test_declining(self, setup, intake):
        work_item = intake.submit()

        assert decide(setup, work_item, status=-1).status_code == 200

        assert intake_issue(work_item).status == -1
        work_item.refresh_from_db()
        assert work_item.state_id == intake.triage.id

    def test_snoozing_needs_a_date(self, setup, intake):
        work_item = intake.submit()
        until = (timezone.now() + timedelta(days=3)).date().isoformat()

        assert decide(setup, work_item, status=0).status_code == 400
        assert decide(setup, work_item, status=0, snoozed_till=until).status_code == 200

        stored = intake_issue(work_item)
        assert stored.status == 0
        assert stored.snoozed_till is not None

    def test_marking_a_duplicate_needs_the_original(self, setup, intake):
        work_item = intake.submit()
        original = make_work_item(setup, setup.users["admin"], name="Original")

        assert decide(setup, work_item, status=2).status_code == 400
        assert decide(setup, work_item, status=2, duplicate_to=str(original.id)).status_code == 200

        stored = intake_issue(work_item)
        assert (stored.status, stored.duplicate_to_id) == (2, original.id)

    def test_the_original_must_be_in_the_same_project(self, setup, intake):
        work_item = intake.submit()
        elsewhere = make_work_item(setup, setup.users["admin"], project=setup.other_project)

        response = decide(setup, work_item, status=2, duplicate_to=str(elsewhere.id))

        assert response.status_code == 400
        assert intake_issue(work_item).status == -2

    @pytest.mark.parametrize("body", [{"status": 5}, {"status": "accept"}, {"name": "x"}, {"issue": {"name": "x"}}, {}])
    def test_rejects_other_requests(self, setup, intake, body):
        work_item = intake.submit()

        response = setup.clients["admin"].patch(url(setup, work_item), body, format="json")

        assert response.status_code == 400
        assert intake_issue(work_item).status == -2
        work_item.refresh_from_db()
        assert work_item.name == "Request"


@pytest.mark.unit
@pytest.mark.django_db
class TestAccess:
    @pytest.mark.parametrize("client", ["member", "guest"])
    def test_only_admins_triage(self, setup, intake, client):
        work_item = intake.submit()

        response = decide(setup, work_item, client=client, status=1)

        assert response.status_code == 403
        assert "Only project admins" in response.json()["error"]
        assert intake_issue(work_item).status == -2

    def test_workspace_admins_triage_too(self, setup, intake):
        member = setup.users["member"]
        WorkspaceMember.objects.create(workspace=setup.workspace, member=member, role=ADMIN)
        work_item = intake.submit()

        assert decide(setup, work_item, client="member", status=-1).status_code == 200
        assert intake_issue(work_item).status == -1

    def test_only_intake_work_items(self, setup, intake):
        regular = make_work_item(setup, setup.users["admin"])
        missing = SimpleNamespace(id=uuid4())

        assert decide(setup, regular, status=1).status_code == 404
        assert decide(setup, missing, status=1).status_code == 404

    def test_intake_switched_off(self, setup, intake):
        work_item = intake.submit()
        setup.project.intake_view = False
        setup.project.save()

        response = decide(setup, work_item, status=1)

        assert response.status_code == 400
        assert "not enabled for this project" in response.json()["error"]
        assert intake_issue(work_item).status == -2

    def test_non_members_get_nothing(self, setup, intake):
        outsider = UserFactory()
        WorkspaceMember.objects.create(workspace=setup.workspace, member=outsider, role=MEMBER)
        work_item = intake.submit()

        response = client_for(outsider).patch(url(setup, work_item), {"status": 1}, format="json")

        assert response.status_code == 403
        assert intake_issue(work_item).status == -2
