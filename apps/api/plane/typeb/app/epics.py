# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Epics for the web app, at the paths its epic store and services call (`/projects/<id>/epics/...`), which Plane
serves only in its paid edition.

An epic is a work item, so these are Plane's own work item views behind an epic check: the same people may do the
same things, with the same activity, notifications and webhooks. What they add:

- `epics/` lists only epics, and creating one gives it the project's epic type (epics must be on).
- every `epics/<id>/...` route answers 404 for a work item that isn't an epic of the project;
- `epics/<id>/issues/` lists and adds the epic's work items (its children); epics can't be added;
- `epics/<id>/analytics/` counts the epic's work items by state group, for its progress;
- `epics/<id>/history/` takes the epic store's activity types (epic-property, epic-comment);
- `epics/enable/` turns epics on or off for a project (project admins);
- `epics-user-properties/` keeps each person's display settings for the epics list, apart from the work items list's.

The rules are in plane/typeb/epics.py.
"""

# Third party imports
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

# Module imports
from plane.app.permissions import ROLE, ProjectAdminPermission, ProjectLitePermission, allow_permission
from plane.app.views.base import BaseAPIView
from plane.app.views.issue.activity import IssueActivityEndpoint
from plane.app.views.issue.archive import IssueArchiveViewSet
from plane.app.views.issue.attachment import IssueAttachmentV2Endpoint
from plane.app.views.issue.base import IssueDetailEndpoint, IssueListEndpoint, IssueViewSet
from plane.app.views.issue.comment import IssueCommentViewSet
from plane.app.views.issue.link import IssueLinkViewSet
from plane.app.views.issue.reaction import IssueReactionViewSet
from plane.app.views.issue.relation import IssueRelationViewSet
from plane.app.views.issue.sub_issue import SubIssuesEndpoint
from plane.app.views.issue.subscriber import IssueSubscriberViewSet
from plane.db.models import Issue
from plane.typeb.api.views import error
from plane.typeb.epics import (
    EPIC_CANT_BE_CHILD,
    EPICS_OFF,
    NOT_AN_EPIC,
    disable_epics,
    enable_epics,
    epic_type,
    progress,
    release_work_items,
)
from plane.typeb.models import EpicUserProperty
from plane.typeb.work_item_types import WorkItemTypeSerializer


class EpicOnly:
    """Answers 404 unless the work item in the URL (kwarg `epic_kwarg`) is an epic of the URL's project."""

    epic_kwarg = "issue_id"

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        work_item_id = kwargs.get(self.epic_kwarg)
        if (
            work_item_id
            and not Issue.objects.filter(
                pk=work_item_id,
                project_id=kwargs.get("project_id"),
                workspace__slug=kwargs.get("slug"),
                type__is_epic=True,
            ).exists()
        ):
            raise NotFound(NOT_AN_EPIC)


class EpicViewSet(EpicOnly, IssueViewSet):
    """Plane's work item list, create, get, update and delete, for epics."""

    epic_kwarg = "pk"

    def get_queryset(self):
        # Plane's queryset, without its exclusion of epics from the work items list.
        return Issue.issue_objects.filter(
            project_id=self.kwargs.get("project_id"),
            workspace__slug=self.kwargs.get("slug"),
            type__is_epic=True,
        ).distinct()

    def create(self, request, slug, project_id):
        issue_type = epic_type(project_id, active_only=True)
        if issue_type is None:
            return error(EPICS_OFF, status.HTTP_400_BAD_REQUEST)
        if request.data.get("parent_id"):
            return error(EPIC_CANT_BE_CHILD, status.HTTP_400_BAD_REQUEST)
        request.data["type_id"] = str(issue_type.id)
        return super().create(request, slug=slug, project_id=project_id)

    @allow_permission([ROLE.ADMIN], creator=True, model=Issue)
    def destroy(self, request, slug, project_id, pk=None):
        # The epic's work items stay, without a parent: Issue.parent cascades, so Plane's soft delete would otherwise
        # delete them with the epic.
        release_work_items(pk)
        return super().destroy(request, slug=slug, project_id=project_id, pk=pk)


class EpicDetailListEndpoint(IssueDetailEndpoint):
    """Plane's work item list with relations (`epics-detail/`), for epics."""

    typeb_epics_only = True


class EpicListByIdsEndpoint(IssueListEndpoint):
    """Plane's work items by id (`?issues=`), for the epic store."""

    def get(self, request, slug, project_id):
        ids = [value for value in request.GET.get("issues", "").split(",") if value]
        epic_ids = Issue.issue_objects.filter(
            workspace__slug=slug, project_id=project_id, pk__in=ids, type__is_epic=True
        ).values_list("id", flat=True)
        if not epic_ids:
            return Response([])
        request.GET._mutable = True
        request.GET["issues"] = ",".join(str(epic_id) for epic_id in epic_ids)
        return super().get(request, slug=slug, project_id=project_id)


class EpicWorkItemsEndpoint(EpicOnly, SubIssuesEndpoint):
    """An epic's work items (its children): list them, and add work items with {"sub_issue_ids": [...]}. To take a
    work item out of the epic, the app clears its parent."""

    def post(self, request, slug, project_id, issue_id):
        ids = request.data.get("sub_issue_ids", []) or []
        if Issue.objects.filter(pk__in=ids, project_id=project_id, type__is_epic=True).exists():
            return error(EPIC_CANT_BE_CHILD, status.HTTP_400_BAD_REQUEST)
        return super().post(request, slug=slug, project_id=project_id, issue_id=issue_id)


class EpicAnalyticsEndpoint(EpicOnly, BaseAPIView):
    """The epic's work items by state group, and the overdue ones (TEpicAnalytics)."""

    permission_classes = [ProjectLitePermission]

    def get(self, request, slug, project_id, issue_id):
        return Response(progress([issue_id])[str(issue_id)])


class EpicActivityEndpoint(EpicOnly, IssueActivityEndpoint):
    """The epic's activity and comments. The epic store asks for epic-property and epic-comment."""

    ACTIVITY_TYPES = {"epic-property": "issue-property", "epic-comment": "issue-comment"}

    def get(self, request, slug, project_id, issue_id):
        activity_type = request.GET.get("activity_type")
        if activity_type in self.ACTIVITY_TYPES:
            request.GET._mutable = True
            request.GET["activity_type"] = self.ACTIVITY_TYPES[activity_type]
        return super().get(request, slug=slug, project_id=project_id, issue_id=issue_id)


class EpicCommentViewSet(EpicOnly, IssueCommentViewSet):
    pass


class EpicLinkViewSet(EpicOnly, IssueLinkViewSet):
    pass


class EpicReactionViewSet(EpicOnly, IssueReactionViewSet):
    pass


class EpicSubscriberViewSet(EpicOnly, IssueSubscriberViewSet):
    pass


class EpicArchiveViewSet(EpicOnly, IssueArchiveViewSet):
    epic_kwarg = "pk"


class EpicRelationViewSet(EpicOnly, IssueRelationViewSet):
    pass


class EpicAttachmentEndpoint(EpicOnly, IssueAttachmentV2Endpoint):
    pass


class EnableEpicsEndpoint(BaseAPIView):
    """POST turns epics on for the project, DELETE turns them off. Answers with the epic type."""

    permission_classes = [ProjectAdminPermission]

    def post(self, request, slug, project_id):
        return Response(WorkItemTypeSerializer(enable_epics(project_id)).data)

    def delete(self, request, slug, project_id):
        issue_type = disable_epics(project_id)
        return Response(WorkItemTypeSerializer(issue_type).data if issue_type else None)


class EpicUserPropertySerializer(serializers.ModelSerializer):
    """In the shape of Plane's project user properties, which the web app's filter store reads."""

    class Meta:
        model = EpicUserProperty
        fields = [
            "id",
            "filters",
            "display_filters",
            "display_properties",
            "rich_filters",
            "user",
            "project",
            "workspace",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "user", "project", "workspace", "created_at", "updated_at"]


class EpicUserPropertyEndpoint(BaseAPIView):
    """The person's display settings for the project's epics list."""

    def epic_properties(self, request, project_id):
        properties, _ = EpicUserProperty.objects.get_or_create(user=request.user, project_id=project_id)
        return properties

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER, ROLE.GUEST])
    def get(self, request, slug, project_id):
        return Response(EpicUserPropertySerializer(self.epic_properties(request, project_id)).data)

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER, ROLE.GUEST])
    def patch(self, request, slug, project_id):
        serializer = EpicUserPropertySerializer(self.epic_properties(request, project_id), data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)
