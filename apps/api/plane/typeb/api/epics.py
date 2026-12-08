# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Epics in the public v1 API, at the paths of Plane's published v1 epics API (developers.plane.so, Epics):

- projects/<id>/epics/: list (cursor-paginated, pql works too) and create;
- projects/<id>/epics/<id>/: get, update (PATCH) and delete;
- projects/<id>/epics/<id>/issues/: the epic's work items (cursor-paginated), and adding work items
  ({"work_item_ids": [...]}, answered with the work items as a plain array).

An epic is a work item whose type is the project's epic type, so these are Plane's v1 work item views behind an epic
check, answering in the work item shape. Deleting an epic leaves its work items in place, without a parent. The rules
are in plane/typeb/epics.py.
"""

# Python imports
import json

# Django imports
from django.core.serializers.json import DjangoJSONEncoder
from django.db.models import Q
from django.utils import timezone

# Third party imports
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

# Module imports
from plane.api.serializers import IssueSerializer
from plane.api.views.base import BaseAPIView
from plane.api.views.issue import IssueDetailAPIEndpoint, IssueListCreateAPIEndpoint
from plane.app.permissions import ROLE, ProjectEntityPermission
from plane.bgtasks.issue_activities_task import issue_activity
from plane.db.models import Issue, ProjectMember
from plane.typeb.api.views import error
from plane.typeb.api.work_items import project_list_response
from plane.typeb.epics import EPIC_CANT_BE_CHILD, EPICS_OFF, NOT_AN_EPIC, epic_type, release_work_items
from plane.utils.host import base_host


def check_epic(slug, project_id, epic_id):
    if not Issue.objects.filter(
        pk=epic_id, project_id=project_id, workspace__slug=slug, type__is_epic=True, project__archived_at__isnull=True
    ).exists():
        raise NotFound(NOT_AN_EPIC)


class EpicListCreateEndpoint(IssueListCreateAPIEndpoint):
    @extend_schema(exclude=True)
    def get(self, request, slug, project_id):
        return project_list_response(self, request, slug, project_id, within=Q(type__is_epic=True))

    @extend_schema(exclude=True)
    def post(self, request, slug, project_id):
        issue_type = epic_type(project_id, active_only=True)
        if issue_type is None:
            return error(EPICS_OFF, status.HTTP_400_BAD_REQUEST)
        if request.data.get("parent_id") or request.data.get("parent"):
            return error(EPIC_CANT_BE_CHILD, status.HTTP_400_BAD_REQUEST)
        request.data["type_id"] = str(issue_type.id)
        request.data.pop("type", None)
        return super().post(request, slug=slug, project_id=project_id)


class EpicDetailEndpoint(IssueDetailAPIEndpoint):
    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        check_epic(kwargs["slug"], kwargs["project_id"], kwargs["pk"])

    @extend_schema(exclude=True)
    def get(self, request, slug, project_id, pk):
        return super().get(request, slug=slug, project_id=project_id, pk=pk)

    @extend_schema(exclude=True)
    def patch(self, request, slug, project_id, pk):
        return super().patch(request, slug=slug, project_id=project_id, pk=pk)

    @extend_schema(exclude=True)
    def delete(self, request, slug, project_id, pk):
        # As Plane's docs say: the epic's work items stay, without a parent. (Issue.parent cascades, so Plane's soft
        # delete would otherwise delete them with the epic.)
        epic = Issue.objects.get(workspace__slug=slug, project_id=project_id, pk=pk)
        is_admin = ProjectMember.objects.filter(
            workspace__slug=slug, member=request.user, role=ROLE.ADMIN.value, project_id=project_id, is_active=True
        ).exists()
        if epic.created_by_id != request.user.id and not is_admin:
            # Plane's rule, checked before the work items are taken out.
            return error("Only admin or creator can delete the work item", status.HTTP_403_FORBIDDEN)
        release_work_items(pk)
        return super().delete(request, slug=slug, project_id=project_id, pk=pk)


class EpicWorkItemsEndpoint(BaseAPIView):
    permission_classes = [ProjectEntityPermission]

    @extend_schema(exclude=True)
    def get(self, request, slug, project_id, epic_id):
        check_epic(slug, project_id, epic_id)
        return project_list_response(self, request, slug, project_id, within=Q(parent_id=epic_id))

    @extend_schema(exclude=True)
    def post(self, request, slug, project_id, epic_id):
        check_epic(slug, project_id, epic_id)
        ids = request.data.get("work_item_ids")
        if not isinstance(ids, list) or not ids:
            return error("work_item_ids must be a list of one or more work item ids.", status.HTTP_400_BAD_REQUEST)
        work_items = list(Issue.issue_objects.filter(workspace__slug=slug, project_id=project_id, pk__in=ids))
        found = {str(work_item.id) for work_item in work_items}
        missing = [str(value) for value in ids if str(value) not in found]
        if missing:
            return error("Some work items aren't in this project.", status.HTTP_400_BAD_REQUEST, work_item_ids=missing)
        if any(work_item.type_id and work_item.type.is_epic for work_item in work_items):
            return error(EPIC_CANT_BE_CHILD, status.HTTP_400_BAD_REQUEST)
        epoch = int(timezone.now().timestamp())
        for work_item in work_items:
            if str(work_item.parent_id) == str(epic_id):
                continue
            current_instance = json.dumps({"parent_id": str(work_item.parent_id) if work_item.parent_id else None})
            work_item.parent_id = epic_id
            work_item.save(update_fields=["parent", "updated_at"])
            issue_activity.delay(
                type="issue.activity.updated",
                requested_data=json.dumps({"parent_id": str(epic_id)}, cls=DjangoJSONEncoder),
                actor_id=str(request.user.id),
                issue_id=str(work_item.id),
                project_id=str(project_id),
                current_instance=current_instance,
                epoch=epoch,
                notification=True,
                origin=base_host(request=request, is_app=True),
            )
        return Response(IssueSerializer(work_items, many=True).data, status=status.HTTP_200_OK)
