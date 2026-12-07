# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Type B's background tasks. Celery finds this module by the app's name (autodiscover_tasks)."""

# Third party imports
from celery import shared_task

# Django imports
from django.db.models import Q

# Module imports
from plane.app.permissions import ROLE
from plane.bgtasks.export_task import create_zip_file, upload_to_s3
from plane.db.models import ExporterHistory, ProjectMember
from plane.typeb.models import WorkLog
from plane.typeb.worklogs import WorkLogExportSerializer, logged_between
from plane.utils.exception_logger import log_exception
from plane.utils.porters.exporter import DataExporter


def exported_work_logs(exporter):
    """The logs a timesheet export holds: in the export's projects that still have time tracking on and that the person
    is still in, on the work items they may see there, within the export's days. Oldest first."""
    user_id = exporter.initiated_by_id
    memberships = ProjectMember.objects.filter(
        workspace_id=exporter.workspace_id,
        member_id=user_id,
        is_active=True,
        project_id__in=exporter.project or [],
        project__archived_at__isnull=True,
        project__is_time_tracking_enabled=True,
    ).values_list("project_id", "role", "project__guest_view_all_features")

    visible = Q(pk__in=[])
    for project_id, role, guests_see_everything in memberships:
        if role > ROLE.GUEST.value or guests_see_everything:
            visible |= Q(project_id=project_id)
        else:
            visible |= Q(project_id=project_id, issue__created_by_id=user_id)

    work_logs = WorkLog.objects.filter(visible, workspace_id=exporter.workspace_id, issue__deleted_at__isnull=True)
    return (
        logged_between(work_logs, exporter.filters or {})
        .select_related("issue", "issue__project", "logged_by")
        .order_by("logged_at", "issue__project__identifier", "issue__sequence_id", "created_at")
    )


def timesheet(exporter, work_logs):
    """(filename, content) of the timesheet in the export's format. A CSV with no rows still has its header row."""
    data_exporter = DataExporter(WorkLogExportSerializer, format_type=exporter.provider)
    filename, content = data_exporter.export(f"{exporter.workspace.slug}-worklogs", work_logs)
    if exporter.provider == "csv" and not content:
        content = ",".join(field.replace("_", " ").title() for field in WorkLogExportSerializer.Meta.fields) + "\r\n"
    return filename, content


@shared_task
def worklog_export_task(token_id):
    """Makes a timesheet export (ExporterHistory of type issue_worklogs) into a zip and uploads it, as Plane's work
    item export does."""
    exporter = ExporterHistory.objects.select_related("workspace").get(token=token_id)
    try:
        exporter.status = "processing"
        exporter.save(update_fields=["status"])
        files = [timesheet(exporter, exported_work_logs(exporter))]
        upload_to_s3(create_zip_file(files), exporter.workspace_id, token_id, exporter.workspace.slug)
    except Exception as e:
        exporter.status = "failed"
        exporter.reason = str(e)
        exporter.save(update_fields=["status", "reason"])
        log_exception(e)
