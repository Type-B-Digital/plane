# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Relations between work items in the public v1 API, in the shape of Plane's published dependencies, custom relations
and relation definitions API, so the official MCP server's workitem_relation tool works unchanged.

This edition keeps every relation in Plane's own issue_relations table, with fixed types. The API shows them the two
ways the paid edition does:

- Dependencies: blocking / blocked_by, start_before / start_after and finish_before / finish_after, read from the work
  item's side. Each pair is one stored type read in one direction or the other.
- Custom relations: "relates to", "duplicate of" and "implements" / "implemented by". The paid edition lets a workspace
  define its own; here these three are built in, listed as relation definitions with fixed ids, and none can be added.

Two work items have at most one relation between them: adding a different one is refused until the old one is
removed. Access follows Plane's v1 relation endpoints (ProjectEntityPermission: project members read, members and
admins write), and a work item the caller may not see is never listed, related or unrelated.
"""

# Python imports
import json
from uuid import UUID, uuid5

# Django imports
from django.contrib.postgres.aggregates import ArrayAgg
from django.contrib.postgres.fields import ArrayField
from django.db import transaction
from django.db.models import Exists, OuterRef, Q, Subquery, UUIDField, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

# Third party imports
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers, status
from rest_framework.response import Response

# Module imports
from plane.api.views.base import BaseAPIView
from plane.api.views.issue import guest_cannot_view_issue, visible_issue_q
from plane.app.permissions import ProjectEntityPermission, WorkspaceUserPermission
from plane.bgtasks.issue_activities_task import issue_activity
from plane.db.models import Issue, IssueAssignee, IssueLabel, IssueRelation, Workspace
from plane.typeb.api.views import error
from plane.utils.host import base_host

# Dependency types as the API names them, read from the work item in the URL: (stored type, whether that work item is
# the stored row's related_issue). A stored row reads "issue <type> related_issue", e.g. "WEB-1 blocked_by WEB-2".
DEPENDENCIES = {
    "blocked_by": ("blocked_by", False),
    "blocking": ("blocked_by", True),
    "start_before": ("start_before", False),
    "start_after": ("start_before", True),
    "finish_before": ("finish_before", False),
    "finish_after": ("finish_before", True),
}

# Custom relation labels, the same way round. "relates to" and "duplicate of" read the same from both sides.
CUSTOM_LABELS = {
    "relates to": ("relates_to", False),
    "duplicate of": ("duplicate", False),
    "implemented by": ("implemented_by", False),
    "implements": ("implemented_by", True),
}
SYMMETRIC_TYPES = frozenset({"relates_to", "duplicate"})
# The relation_type Plane's activity log uses for each label, from the work item's side.
CUSTOM_ACTIVITY_TYPES = {
    "relates to": "relates_to",
    "duplicate of": "duplicate",
    "implemented by": "implemented_by",
    "implements": "implements",
}
DEPENDENCY_STORED_TYPES = frozenset(stored for stored, _ in DEPENDENCIES.values())
CUSTOM_STORED_TYPES = frozenset(stored for stored, _ in CUSTOM_LABELS.values())

# Fixed ids for the built-in definitions, the same in every workspace.
DEFINITION_NAMESPACE = UUID("3f0c6a52-1b5e-4c55-9a39-2f4d1e7b8c61")
DEFINITIONS = (
    {"key": "relates_to", "name": "Relates to", "outward": "relates to", "inward": "relates to", "sort_order": 1000},
    {"key": "duplicate", "name": "Duplicate", "outward": "duplicate of", "inward": "duplicate of", "sort_order": 2000},
    {
        "key": "implemented_by",
        "name": "Implements",
        "outward": "implements",
        "inward": "implemented by",
        "sort_order": 3000,
    },
)
DEFINITION_IDS = {str(uuid5(DEFINITION_NAMESPACE, definition["key"])): definition for definition in DEFINITIONS}
NO_CUSTOM_DEFINITIONS = (
    'This edition has three built-in relation types ("relates to", "duplicate of" and "implements") plus the '
    "dependency types, and custom relation types can't be created, changed or removed."
)

# Request bodies
# ---------------------------------------------------------------------------------------------------------------------

MAX_WORK_ITEMS = 100


class DependencyCreateSerializer(serializers.Serializer):
    relation_type = serializers.ChoiceField(choices=sorted(DEPENDENCIES))
    work_item_ids = serializers.ListField(
        child=serializers.UUIDField(), min_length=1, max_length=MAX_WORK_ITEMS, allow_empty=False
    )


class CustomRelationCreateSerializer(serializers.Serializer):
    relation_definition_id = serializers.UUIDField()
    relation_definition_type = serializers.CharField()
    work_item_ids = serializers.ListField(
        child=serializers.UUIDField(), min_length=1, max_length=MAX_WORK_ITEMS, allow_empty=False
    )

    def validate(self, data):
        definition = DEFINITION_IDS.get(str(data["relation_definition_id"]))
        if definition is None:
            raise serializers.ValidationError(
                {"relation_definition_id": "Unknown relation definition. List them at work-item-relation-definitions/."}
            )
        label = data["relation_definition_type"].strip().lower()
        if label not in (definition["outward"], definition["inward"]):
            raise serializers.ValidationError(
                {
                    "relation_definition_type": f'"{definition["name"]}" is "{definition["outward"]}" one way and '
                    f'"{definition["inward"]}" the other.'
                }
            )
        data["label"] = label
        return data


# Responses
# ---------------------------------------------------------------------------------------------------------------------


def ids_of(model, column):
    """A work item's label or assignee ids, as one array, for annotating a work item queryset."""
    return Coalesce(
        Subquery(
            model.objects.filter(issue_id=OuterRef("pk"))
            .order_by()
            .values("issue_id")
            .annotate(ids=ArrayAgg(column))
            .values("ids")
        ),
        Value([], output_field=ArrayField(UUIDField())),
    )


def work_item_rows(work_items):
    """Work items as the paid edition returns them in relation responses, keyed by id."""
    rows = work_items.annotate(
        label_ids=ids_of(IssueLabel, "label_id"), assignee_ids=ids_of(IssueAssignee, "assignee_id")
    ).values(
        "id",
        "name",
        "sequence_id",
        "project_id",
        "project__identifier",
        "state_id",
        "priority",
        "type_id",
        "sort_order",
        "label_ids",
        "assignee_ids",
        "created_at",
        "updated_at",
        "created_by_id",
        "updated_by_id",
    )
    return {
        row["id"]: {
            "id": row["id"],
            "name": row["name"],
            "sequence_id": row["sequence_id"],
            "project_id": row["project_id"],
            "project_identifier": row["project__identifier"],
            "state_id": row["state_id"],
            "priority": row["priority"],
            "type_id": row["type_id"],
            "is_epic": False,
            "label_ids": row["label_ids"],
            "assignee_ids": row["assignee_ids"],
            "sort_order": row["sort_order"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "created_by": row["created_by_id"],
            "updated_by": row["updated_by_id"],
        }
        for row in rows
    }


def with_relation_type(row, relation_type):
    return {**row, "relation_type": relation_type}


# Reading relations
# ---------------------------------------------------------------------------------------------------------------------


def dependency_type(stored_type, is_related_side):
    return next(name for name, side in DEPENDENCIES.items() if side == (stored_type, is_related_side))


def custom_label(stored_type, is_related_side):
    if stored_type in SYMMETRIC_TYPES:
        is_related_side = False
    return next(label for label, side in CUSTOM_LABELS.items() if side == (stored_type, is_related_side))


def pair_relations(work_item, others):
    """Stored relations between `work_item` and any of `others`, in either direction."""
    return IssueRelation.objects.filter(
        Q(issue_id=work_item.id, related_issue_id__in=others) | Q(related_issue_id=work_item.id, issue_id__in=others),
        workspace_id=work_item.workspace_id,
    )


def other_side(relation, work_item):
    is_related_side = relation.related_issue_id == work_item.id
    return (relation.issue_id if is_related_side else relation.related_issue_id), is_related_side


def describe(relation, work_item):
    """How a stored relation reads from `work_item`'s side: a dependency type or a custom label."""
    _, is_related_side = other_side(relation, work_item)
    if relation.relation_type in DEPENDENCY_STORED_TYPES:
        return dependency_type(relation.relation_type, is_related_side)
    return custom_label(relation.relation_type, is_related_side)


def identifier(row):
    return f"{row['project_identifier']}-{row['sequence_id']}"


# Endpoints
# ---------------------------------------------------------------------------------------------------------------------


class RelationBaseEndpoint(BaseAPIView):
    permission_classes = [ProjectEntityPermission]
    # Lets the OpenAPI generator see the model; the views build their own querysets.
    queryset = IssueRelation.objects.none()
    stored_types = frozenset()

    def work_item(self):
        """The work item in the URL, or a 404 if it doesn't exist or the user may not see it."""
        work_item = Issue.objects.get(
            workspace__slug=self.workspace_slug,
            project_id=self.project_id,
            project__archived_at__isnull=True,
            pk=self.kwargs["work_item_id"],
        )
        if guest_cannot_view_issue(self.request.user.id, work_item, self.workspace_slug):
            raise Issue.DoesNotExist()
        return work_item

    def visible(self, work_items):
        """Narrows `work_items` to those the user may see, in unarchived projects of this workspace."""
        return work_items.filter(workspace__slug=self.workspace_slug, project__archived_at__isnull=True).filter(
            Exists(Issue.objects.filter(pk=OuterRef("pk")).filter(visible_issue_q(self.request.user)))
        )

    def relations_of(self, work_item):
        """This endpoint's kind of relations of `work_item`, to work items the user may see."""
        relations = pair_relations(work_item, self.visible(Issue.objects.all()).values("id"))
        return relations.filter(relation_type__in=self.stored_types).order_by("created_at")

    def grouped(self, work_item, keys, read_as):
        relations = list(self.relations_of(work_item))
        rows = work_item_rows(Issue.objects.filter(pk__in=[other_side(r, work_item)[0] for r in relations]))
        groups = {key: [] for key in keys}
        for relation in relations:
            other_id, is_related_side = other_side(relation, work_item)
            if other_id in rows:
                key = read_as(relation.relation_type, is_related_side)
                if all(row["id"] != other_id for row in groups[key]):
                    groups[key].append(with_relation_type(rows[other_id], key))
        return groups

    def add(self, request, work_item, stored_type, is_related_side, name, activity_type, work_item_ids):
        """Relates `work_item` to each of `work_item_ids` as `name` reads from its side, refusing conflicts."""
        if not Issue.issue_objects.filter(pk=work_item.pk).exists():
            return error("Archived, draft and intake work items can't be related.", status.HTTP_400_BAD_REQUEST)
        targets = list(dict.fromkeys(work_item_ids))
        if work_item.id in targets:
            return error("A work item can't be related to itself.", status.HTTP_400_BAD_REQUEST)
        found = set(self.visible(Issue.issue_objects.filter(pk__in=targets)).values_list("id", flat=True))
        missing = [str(target) for target in targets if target not in found]
        if missing:
            return error(
                "Some work items don't exist, aren't open (archived, draft or in intake), or you can't see them.",
                status.HTTP_400_BAD_REQUEST,
                work_item_ids=missing,
            )

        rows = work_item_rows(Issue.objects.filter(pk__in=targets))
        existing, conflicts = set(), []
        for relation in pair_relations(work_item, targets):
            other_id, other_is_related_side = other_side(relation, work_item)
            same_direction = stored_type in SYMMETRIC_TYPES or other_is_related_side == is_related_side
            if relation.relation_type == stored_type and same_direction:
                existing.add(other_id)
            else:
                conflicts.append((other_id, describe(relation, work_item)))
        conflicts = [(other_id, current) for other_id, current in conflicts if other_id not in existing]
        if conflicts:
            return error(
                "Two work items can have only one relation. Remove the current one first: this work item is already "
                + "; ".join(f'"{current}" {identifier(rows[other_id])}' for other_id, current in conflicts)
                + ".",
                status.HTTP_409_CONFLICT,
                conflicts=[
                    {"work_item_id": str(other_id), "identifier": identifier(rows[other_id]), "relation_type": current}
                    for other_id, current in conflicts
                ],
            )

        new = [target for target in targets if target not in existing]
        with transaction.atomic():
            IssueRelation.objects.bulk_create(
                [
                    IssueRelation(
                        issue_id=target if is_related_side else work_item.id,
                        related_issue_id=work_item.id if is_related_side else target,
                        relation_type=stored_type,
                        project_id=work_item.project_id,
                        workspace_id=work_item.workspace_id,
                        created_by=request.user,
                        updated_by=request.user,
                    )
                    for target in new
                ]
            )
        if new:
            issue_activity.delay(
                type="issue_relation.activity.created",
                requested_data=json.dumps({"relation_type": activity_type, "issues": [str(target) for target in new]}),
                actor_id=str(request.user.id),
                issue_id=str(work_item.id),
                project_id=str(work_item.project_id),
                current_instance=None,
                epoch=int(timezone.now().timestamp()),
                notification=True,
                origin=base_host(request=request, is_app=True),
            )
        return Response(
            [with_relation_type(rows[target], name) for target in targets],
            status=status.HTTP_201_CREATED if new else status.HTTP_200_OK,
        )

    def remove(self, request, work_item, related_work_item_id, activity_type_of):
        """Removes this endpoint's kind of relation between `work_item` and the other work item."""
        if not self.visible(Issue.objects.filter(pk=related_work_item_id)).exists():
            return error("Work item not found.", status.HTTP_404_NOT_FOUND)
        relations = list(pair_relations(work_item, [related_work_item_id]).filter(relation_type__in=self.stored_types))
        if not relations:
            return error(self.nothing_to_remove, status.HTTP_404_NOT_FOUND)
        for relation in relations:
            relation_type = activity_type_of(describe(relation, work_item))
            relation.delete()
            issue_activity.delay(
                type="issue_relation.activity.deleted",
                requested_data=json.dumps({"related_issue": str(related_work_item_id), "relation_type": relation_type}),
                actor_id=str(request.user.id),
                issue_id=str(work_item.id),
                project_id=str(work_item.project_id),
                current_instance=None,
                epoch=int(timezone.now().timestamp()),
                notification=True,
                origin=base_host(request=request, is_app=True),
            )
        return Response(status=status.HTTP_204_NO_CONTENT)


class DependencyListCreateEndpoint(RelationBaseEndpoint):
    stored_types = DEPENDENCY_STORED_TYPES

    @extend_schema(
        operation_id="list_work_item_dependencies",
        tags=["Work Item Relations"],
        summary="List a work item's dependencies",
        description="Work items this one blocks or is blocked by, and must start or finish before or after.",
        responses={200: OpenApiResponse(description="The six dependency types, each a list of work items.")},
    )
    def get(self, request, slug, project_id, work_item_id):
        return Response(self.grouped(self.work_item(), DEPENDENCIES, dependency_type))

    @extend_schema(
        operation_id="create_work_item_dependencies",
        tags=["Work Item Relations"],
        summary="Add dependencies to a work item",
        description="relation_type reads from this work item's side: blocking means it blocks the others.",
        request=DependencyCreateSerializer,
        responses={
            201: OpenApiResponse(description="The related work items."),
            200: OpenApiResponse(description="Every dependency already existed."),
            409: OpenApiResponse(description="A work item already has a different relation to this one."),
        },
    )
    def post(self, request, slug, project_id, work_item_id):
        work_item = self.work_item()
        body = DependencyCreateSerializer(data=request.data)
        if not body.is_valid():
            return Response(body.errors, status=status.HTTP_400_BAD_REQUEST)
        name = body.validated_data["relation_type"]
        stored_type, is_related_side = DEPENDENCIES[name]
        return self.add(
            request, work_item, stored_type, is_related_side, name, name, body.validated_data["work_item_ids"]
        )


class DependencyDetailEndpoint(RelationBaseEndpoint):
    stored_types = DEPENDENCY_STORED_TYPES
    nothing_to_remove = "These work items have no dependency between them."

    @extend_schema(
        operation_id="remove_work_item_dependency",
        tags=["Work Item Relations"],
        summary="Remove a dependency",
        responses={204: None, 404: OpenApiResponse(description="No such work item or dependency.")},
    )
    def delete(self, request, slug, project_id, work_item_id, related_work_item_id):
        return self.remove(request, self.work_item(), related_work_item_id, lambda name: name)


class CustomRelationListCreateEndpoint(RelationBaseEndpoint):
    stored_types = CUSTOM_STORED_TYPES

    @extend_schema(
        operation_id="list_work_item_custom_relations",
        tags=["Work Item Relations"],
        summary="List a work item's other relations",
        description="Keyed by label: relates to, duplicate of, implements and implemented by.",
        responses={200: OpenApiResponse(description="Each label, a list of work items.")},
    )
    def get(self, request, slug, project_id, work_item_id):
        return Response(self.grouped(self.work_item(), CUSTOM_LABELS, custom_label))

    @extend_schema(
        operation_id="create_work_item_custom_relations",
        tags=["Work Item Relations"],
        summary="Relate work items",
        description="relation_definition_type is the definition's outward or inward label, read from this work item.",
        request=CustomRelationCreateSerializer,
        responses={
            201: OpenApiResponse(description="The related work items."),
            200: OpenApiResponse(description="Every relation already existed."),
            409: OpenApiResponse(description="A work item already has a different relation to this one."),
        },
    )
    def post(self, request, slug, project_id, work_item_id):
        work_item = self.work_item()
        body = CustomRelationCreateSerializer(data=request.data)
        if not body.is_valid():
            return Response(body.errors, status=status.HTTP_400_BAD_REQUEST)
        label = body.validated_data["label"]
        stored_type, is_related_side = CUSTOM_LABELS[label]
        return self.add(
            request,
            work_item,
            stored_type,
            is_related_side,
            label,
            CUSTOM_ACTIVITY_TYPES[label],
            body.validated_data["work_item_ids"],
        )


class CustomRelationDetailEndpoint(RelationBaseEndpoint):
    stored_types = CUSTOM_STORED_TYPES
    nothing_to_remove = 'These work items aren\'t related ("relates to", "duplicate of" or "implements").'

    @extend_schema(
        operation_id="remove_work_item_custom_relation",
        tags=["Work Item Relations"],
        summary="Remove a relation",
        responses={204: None, 404: OpenApiResponse(description="No such work item or relation.")},
    )
    def delete(self, request, slug, project_id, work_item_id, related_work_item_id):
        return self.remove(request, self.work_item(), related_work_item_id, CUSTOM_ACTIVITY_TYPES.get)


def definition_row(definition_id, definition, workspace_id):
    return {
        "id": definition_id,
        "name": definition["name"],
        "outward": definition["outward"],
        "inward": definition["inward"],
        "is_default": True,
        "is_active": True,
        "color": None,
        "sort_order": definition["sort_order"],
        "workspace": workspace_id,
        "created_at": None,
        "updated_at": None,
    }


def flag(request, name):
    value = request.GET.get(name, "").strip().lower()
    return {"true": True, "false": False}.get(value)


class RelationDefinitionListEndpoint(BaseAPIView):
    permission_classes = [WorkspaceUserPermission]
    queryset = IssueRelation.objects.none()

    @extend_schema(
        operation_id="list_work_item_relation_definitions",
        tags=["Work Item Relations"],
        summary="List relation definitions",
        description="The built-in relation types other than dependencies. All are default and active.",
        responses={200: OpenApiResponse(description="One page holding every definition.")},
    )
    def get(self, request, slug):
        workspace = Workspace.objects.get(slug=slug)
        results = [
            definition_row(definition_id, definition, workspace.id)
            for definition_id, definition in DEFINITION_IDS.items()
            if flag(request, "is_default") is not False and flag(request, "is_active") is not False
        ]
        return Response(
            {
                "grouped_by": None,
                "sub_grouped_by": None,
                "total_count": len(results),
                "next_cursor": f"{len(results) or 1}:1:0",
                "prev_cursor": f"{len(results) or 1}:-1:1",
                "next_page_results": False,
                "prev_page_results": False,
                "count": len(results),
                "total_pages": 1,
                "total_results": len(results),
                "extra_stats": None,
                "results": results,
            }
        )

    @extend_schema(exclude=True)
    def post(self, request, slug):
        return error(NO_CUSTOM_DEFINITIONS, status.HTTP_400_BAD_REQUEST)


class RelationDefinitionDetailEndpoint(BaseAPIView):
    permission_classes = [WorkspaceUserPermission]
    queryset = IssueRelation.objects.none()

    @extend_schema(exclude=True)
    def patch(self, request, slug, definition_id):
        return error(NO_CUSTOM_DEFINITIONS, status.HTTP_400_BAD_REQUEST)

    @extend_schema(exclude=True)
    def delete(self, request, slug, definition_id):
        return error(NO_CUSTOM_DEFINITIONS, status.HTTP_400_BAD_REQUEST)
