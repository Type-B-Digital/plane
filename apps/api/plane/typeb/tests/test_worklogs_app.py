# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Work logs in the web app (session sign-in): the work log endpoints, the project summary and the timesheet export."""

import csv
import io
import zipfile
from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from plane.db.models import ExporterHistory, Project, WorkspaceMember
from plane.typeb.models import WorkLog
from plane.typeb.tasks import exported_work_logs, worklog_export_task
from plane.typeb.tests.helpers import ADMIN, GUEST, MEMBER, make_work_item


@pytest.fixture(autouse=True)
def no_celery():
    with mock.patch("celery.app.task.Task.delay"):
        yield


@pytest.fixture
def app(setup):
    """The setup project with time tracking on, everyone in the workspace, and session clients."""
    Project.objects.filter(pk=setup.project.pk).update(is_time_tracking_enabled=True)
    roles = {"admin": ADMIN, "member": MEMBER, "guest": GUEST, "other_member": MEMBER}
    for name, user in setup.users.items():
        WorkspaceMember.objects.create(workspace=setup.workspace, member=user, role=roles[name])
    setup.sessions = {}
    for name, user in setup.users.items():
        client = APIClient()
        client.force_authenticate(user=user)
        setup.sessions[name] = client
    setup.app_url = f"/api/workspaces/{setup.workspace.slug}"
    return setup


def log(work_item, user, duration=30, **fields):
    return WorkLog.objects.create(
        issue=work_item, project=work_item.project, logged_by=user, duration=duration, **fields
    )


@pytest.mark.unit
@pytest.mark.django_db
class TestWorkLogs:
    def test_logs_lists_changes_and_deletes_with_the_session(self, app):
        work_item = make_work_item(app, app.users["admin"])
        base = f"{app.app_url}/projects/{app.project.id}/issues/{work_item.id}/worklogs/"
        client = app.sessions["member"]

        created = client.post(base, {"duration": 75, "description": "Pairing"}, format="json")
        listed = client.get(base)
        changed = client.patch(f"{base}{created.json()['id']}/", {"duration": 80}, format="json")
        deleted = client.delete(f"{base}{created.json()['id']}/")

        assert (created.status_code, listed.status_code, changed.status_code, deleted.status_code) == (
            201,
            200,
            200,
            204,
        )
        assert created.json()["logged_by"] == str(app.users["member"].id)
        assert [row["id"] for row in listed.json()] == [created.json()["id"]]
        assert changed.json()["duration"] == 80
        assert not WorkLog.objects.exists()

    def test_follows_the_same_rules_as_the_api(self, app):
        work_item = make_work_item(app, app.users["admin"])
        work_log = log(work_item, app.users["other_member"])
        detail = f"{app.app_url}/projects/{app.project.id}/issues/{work_item.id}/worklogs/{work_log.id}/"

        assert app.sessions["member"].delete(detail).status_code == 403
        Project.objects.filter(pk=app.project.pk).update(is_time_tracking_enabled=False)
        assert app.sessions["admin"].delete(detail).status_code == 400


@pytest.mark.unit
@pytest.mark.django_db
class TestSummary:
    def url(self, app):
        return f"{app.app_url}/projects/{app.project.id}/worklogs/summary/"

    def test_totals_the_project_per_work_item_and_per_member(self, app):
        first = make_work_item(app, app.users["admin"], name="Spec")
        second = make_work_item(app, app.users["admin"], name="Build")
        log(first, app.users["member"], duration=30)
        log(first, app.users["admin"], duration=15)
        log(second, app.users["member"], duration=120)
        log(second, app.users["member"], duration=500).delete()

        response = app.sessions["member"].get(self.url(app))

        assert response.status_code == 200
        body = response.json()
        assert (body["duration"], body["entries"]) == (165, 3)
        assert body["work_items"] == [
            {
                "issue_id": str(second.id),
                "name": "Build",
                "sequence_id": second.sequence_id,
                "duration": 120,
                "entries": 1,
            },
            {"issue_id": str(first.id), "name": "Spec", "sequence_id": first.sequence_id, "duration": 45, "entries": 2},
        ]
        assert body["members"] == [
            {"member_id": str(app.users["member"].id), "duration": 150, "entries": 2},
            {"member_id": str(app.users["admin"].id), "duration": 15, "entries": 1},
        ]

    def test_totals_a_range_of_days(self, app):
        work_item = make_work_item(app, app.users["admin"])
        today = timezone.localdate()
        log(work_item, app.users["member"], duration=30, logged_at=today - timedelta(days=8))
        log(work_item, app.users["member"], duration=45, logged_at=today)

        response = app.sessions["member"].get(
            self.url(app), {"logged_at__gte": (today - timedelta(days=6)).isoformat()}
        )

        assert (response.json()["duration"], response.json()["entries"]) == (45, 1)

    def test_an_empty_project_has_nothing_logged(self, app):
        body = app.sessions["admin"].get(self.url(app)).json()

        assert body == {"duration": 0, "entries": 0, "work_items": [], "members": []}

    def test_refused_while_time_tracking_is_off(self, app):
        Project.objects.filter(pk=app.project.pk).update(is_time_tracking_enabled=False)

        response = app.sessions["admin"].get(self.url(app))

        assert response.status_code == 400
        assert "not enabled" in response.json()["error"]

    def test_a_restricted_guest_sees_only_their_own_work_items(self, app):
        theirs = make_work_item(app, app.users["guest"])
        log(theirs, app.users["member"], duration=20)
        log(make_work_item(app, app.users["admin"]), app.users["member"], duration=200)

        body = app.sessions["guest"].get(self.url(app)).json()

        assert body["duration"] == 20
        assert [row["issue_id"] for row in body["work_items"]] == [str(theirs.id)]


@pytest.mark.unit
@pytest.mark.django_db
class TestExportRequest:
    def url(self, app):
        return f"{app.app_url}/worklogs/exports/"

    def test_queues_a_worklog_export_through_the_exporter(self, app):
        start = (timezone.localdate() - timedelta(days=7)).isoformat()

        with mock.patch("plane.typeb.app.worklogs.worklog_export_task.delay") as delay:
            response = app.sessions["member"].post(
                self.url(app), {"provider": "csv", "logged_at__gte": start}, format="json"
            )

        assert response.status_code == 201
        exporter = ExporterHistory.objects.get()
        assert (exporter.type, exporter.provider, exporter.initiated_by_id) == (
            "issue_worklogs",
            "csv",
            app.users["member"].id,
        )
        # Only projects with time tracking on: the other project has it off (and the member isn't in it).
        assert exporter.project == [app.project.id]
        assert exporter.filters == {"logged_at__gte": start}
        delay.assert_called_once_with(token_id=exporter.token)
        assert response.json()["status"] == "queued"

    def test_csv_by_default(self, app):
        with mock.patch("plane.typeb.app.worklogs.worklog_export_task.delay"):
            app.sessions["admin"].post(self.url(app), {}, format="json")

        assert ExporterHistory.objects.get().provider == "csv"

    def test_refuses_projects_without_time_tracking(self, app):
        with mock.patch("plane.typeb.app.worklogs.worklog_export_task.delay") as delay:
            response = app.sessions["admin"].post(
                self.url(app), {"project": [str(app.other_project.id)]}, format="json"
            )

        assert response.status_code == 400
        delay.assert_not_called()
        assert not ExporterHistory.objects.exists()

    def test_refuses_an_unknown_format(self, app):
        response = app.sessions["admin"].post(self.url(app), {"provider": "pdf"}, format="json")

        assert response.status_code == 400

    def test_workspace_guests_cannot_export(self, app):
        assert app.sessions["guest"].post(self.url(app), {}, format="json").status_code == 403

    def test_lists_only_the_callers_worklog_exports(self, app):
        member, admin = app.users["member"], app.users["admin"]
        mine = ExporterHistory.objects.create(
            workspace=app.workspace, initiated_by=member, provider="csv", type="issue_worklogs"
        )
        ExporterHistory.objects.create(
            workspace=app.workspace, initiated_by=admin, provider="csv", type="issue_worklogs"
        )
        ExporterHistory.objects.create(
            workspace=app.workspace, initiated_by=member, provider="csv", type="issue_exports"
        )

        response = app.sessions["member"].get(self.url(app))

        assert [row["id"] for row in response.json()] == [str(mine.id)]


def export_for(app, user, **fields):
    return ExporterHistory.objects.create(
        workspace=app.workspace,
        initiated_by=user,
        provider="csv",
        type="issue_worklogs",
        project=[app.project.id, app.other_project.id],
        **fields,
    )


@pytest.mark.unit
@pytest.mark.django_db
class TestExportedWorkLogs:
    def test_the_logs_the_person_could_see_oldest_first(self, app):
        work_item = make_work_item(app, app.users["admin"])
        today = timezone.localdate()
        newer = log(work_item, app.users["admin"], logged_at=today)
        older = log(work_item, app.users["other_member"], logged_at=today - timedelta(days=1))
        log(work_item, app.users["admin"]).delete()
        # The member isn't in the other project, so its logs stay out even with time tracking on there.
        Project.objects.filter(pk=app.other_project.pk).update(is_time_tracking_enabled=True)
        log(make_work_item(app, app.users["admin"], project=app.other_project), app.users["admin"])

        assert list(exported_work_logs(export_for(app, app.users["member"]))) == [older, newer]

    def test_leaves_out_projects_with_time_tracking_turned_off_since(self, app):
        log(make_work_item(app, app.users["admin"]), app.users["admin"])
        exporter = export_for(app, app.users["admin"])
        Project.objects.filter(pk=app.project.pk).update(is_time_tracking_enabled=False)

        assert not exported_work_logs(exporter).exists()

    def test_a_restricted_guest_gets_only_logs_on_their_own_work_items(self, app):
        theirs = log(make_work_item(app, app.users["guest"]), app.users["member"])
        log(make_work_item(app, app.users["admin"]), app.users["member"])

        assert list(exported_work_logs(export_for(app, app.users["guest"]))) == [theirs]

    def test_keeps_to_the_days_asked_for(self, app):
        work_item = make_work_item(app, app.users["admin"])
        today = timezone.localdate()
        log(work_item, app.users["admin"], logged_at=today - timedelta(days=9))
        recent = log(work_item, app.users["admin"], logged_at=today - timedelta(days=2))
        exporter = export_for(
            app, app.users["admin"], filters={"logged_at__gte": (today - timedelta(days=7)).isoformat()}
        )

        assert list(exported_work_logs(exporter)) == [recent]


def uploaded_csv(upload):
    """The rows of the CSV in the zip passed to upload_to_s3."""
    with zipfile.ZipFile(upload.call_args.args[0]) as archive:
        (name,) = archive.namelist()
        return name, list(csv.reader(io.StringIO(archive.read(name).decode())))


@pytest.mark.unit
@pytest.mark.django_db
class TestExportTask:
    def test_writes_a_timesheet_csv_and_uploads_it(self, app):
        Project.objects.filter(pk=app.project.pk).update(identifier="PG")
        work_item = make_work_item(app, app.users["admin"], name="Spec")
        member = app.users["member"]
        day = timezone.localdate() - timedelta(days=1)
        log(work_item, member, duration=90, description="Drafted it", logged_at=day)
        exporter = export_for(app, member)

        with mock.patch("plane.typeb.tasks.upload_to_s3") as upload:
            worklog_export_task(exporter.token)

        name, rows = uploaded_csv(upload)
        assert name == f"{app.workspace.slug}-worklogs.csv"
        assert rows[0] == [
            "Date",
            "Project",
            "Project Name",
            "Work Item",
            "Work Item Name",
            "Member",
            "Member Email",
            "Minutes",
            "Hours",
            "Description",
            "Logged On",
        ]
        assert rows[1][:10] == [
            day.isoformat(),
            "PG",
            app.project.name,
            f"PG-{work_item.sequence_id}",
            "Spec",
            member.display_name,
            member.email,
            "90",
            "1.50",
            "Drafted it",
        ]
        assert upload.call_args.args[1:] == (app.workspace.id, exporter.token, app.workspace.slug)
        exporter.refresh_from_db()
        assert exporter.status == "processing"

    def test_an_empty_timesheet_still_has_its_header(self, app):
        exporter = export_for(app, app.users["member"])

        with mock.patch("plane.typeb.tasks.upload_to_s3") as upload:
            worklog_export_task(exporter.token)

        _, rows = uploaded_csv(upload)
        assert rows == [rows[0]]
        assert rows[0][0] == "Date"

    def test_a_failure_marks_the_export_failed(self, app):
        exporter = export_for(app, app.users["member"])

        with mock.patch("plane.typeb.tasks.upload_to_s3", side_effect=RuntimeError("storage is down")):
            worklog_export_task(exporter.token)

        exporter.refresh_from_db()
        assert (exporter.status, exporter.reason) == ("failed", "storage is down")
