# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Work item types: the rules, the serializers and turning types on for a project. Shared by the v1 API
(plane/typeb/api/work_item_types.py), the web app's endpoints (plane/typeb/app/work_item_types.py), the work item
serializers' type check and the signals in plane/typeb/signals.py.

Plane's own tables hold everything: IssueType (workspace-owned), ProjectIssueType (links a type to a project) and
Issue.type. This edition keeps types per project, as Plane's paid edition does in its project mode: each type is made in
one project's settings and linked to that project only. The rules:

- Types are off until a project admin turns them on (Project.is_issue_type_enabled). Turning them on makes the
  project's default type, "Work item", and gives it to every work item the project already has. As in Plane, types
  can't be turned off again; a request that tries leaves them on.
- With types on, every work item has a type. A new work item gets the project's default type unless it names another.
  With types off, work items have none and naming one is refused.
- A type has a name (unique in the project, ignoring case), a description, an icon (logo_props), and is active or not.
  One type is the project's default: it must be active and can't be deleted.
- Deactivating a type keeps it on the work items that have it; it just can't be picked for new work items or type
  changes. A type can be deleted only while no work item has it (archived and draft work items count), so a deletion
  never changes a work item. Deactivate a type that is still in use instead.
- Project members (guests too) read a project's types. Making, changing and deleting them, and turning types on, are
  for project admins (and workspace admins in the project), as in the app's project settings.
- Epics are work items whose type is the project's epic type (is_epic); plane/typeb/epics.py has their rules. The
  epic type is listed with the project's types but isn't a "type" in the sense above: it can't be the default, its
  name stays "Epic", and work items get it whether or not types are on, while epics are on.
"""

# Django imports
from django.db import transaction
from django.db.models import Prefetch
from django.db.models.functions import Lower

# Third party imports
from rest_framework import serializers

# Module imports
from plane.db.models import Issue, IssueType, Project, ProjectMember
from plane.db.models.issue_type import ProjectIssueType
from plane.typeb.epics import EPIC_CANT_BE_CHILD, EPIC_NAME_RESERVED, EPIC_TYPE_NAME, EPICS_OFF

DEFAULT_TYPE_NAME = "Work item"
# A logo the web app's Logo component draws: a white Layers icon on a blue square.
DEFAULT_LOGO = {"in_use": "icon", "icon": {"name": "Layers", "color": "#ffffff", "background_color": "#2563eb"}}

TYPES_OFF = (
    "Work item types are off in this project. A project admin can turn them on in the project's settings, under Work "
    "item types."
)
TYPES_ALWAYS_ON = "Work item types can't be turned off once they're on."
TYPE_NOT_IN_PROJECT = "type_id must be a work item type of this project."
TYPE_INACTIVE = "This work item type isn't active, so it can't be given to work items. Pick an active one."
TYPE_REQUIRED = "Work items in this project need a type. Pick one of the project's work item types."
EPIC_NOT_ALLOWED = "Work items can't be made epics here. Create the epic on its own."
EPIC_FLAG_FIXED = "A type's is_epic can't be changed. To turn epics on, create the type named \"Epic\"."
EPIC_CANT_BE_DEFAULT = "The epic type can't be the default work item type."
DEFAULT_CANT_BE_INACTIVE = "The project's default work item type must stay active. Make another type the default first."
DEFAULT_CANT_BE_DELETED = "The project's default work item type can't be deleted. Make another type the default first."
DEFAULT_MUST_BE_ACTIVE = "Activate this type before making it the default."
TYPE_IN_USE = (
    "Work items still have this type, so it can't be deleted: give them another type first, or deactivate the type "
    "instead."
)


def name_taken(name):
    return f'This project already has a work item type named "{name}".'


# Queries


def with_project_links(types):
    """The types with their live project links loaded in one query, for project_ids in the v1 shape."""
    return types.prefetch_related(
        Prefetch(
            "project_issue_types",
            queryset=ProjectIssueType.objects.filter(deleted_at__isnull=True).only("id", "issue_type_id", "project_id"),
            to_attr="live_project_links",
        )
    )


def project_types(project_id):
    """The project's work item types (epic types included), by level then name."""
    return with_project_links(
        IssueType.objects.filter(
            project_issue_types__project_id=project_id,
            project_issue_types__deleted_at__isnull=True,
        )
        .distinct()
        .order_by("level", Lower("name"), "created_at")
    )


def workspace_types(slug, user):
    """The types of every project in the workspace the user is an active member of, for lists that span projects."""
    project_ids = ProjectMember.objects.filter(
        workspace__slug=slug, member=user, is_active=True, project__archived_at__isnull=True
    ).values("project_id")
    return with_project_links(
        IssueType.objects.filter(
            workspace__slug=slug,
            project_issue_types__project_id__in=project_ids,
            project_issue_types__deleted_at__isnull=True,
        )
        .distinct()
        .order_by("level", Lower("name"), "created_at")
    )


def default_type_id(project_id):
    """The id of the project's default type when the project has types on, else None."""
    return (
        ProjectIssueType.objects.filter(
            project_id=project_id,
            project__is_issue_type_enabled=True,
            is_default=True,
            issue_type__deleted_at__isnull=True,
        )
        .values_list("issue_type_id", flat=True)
        .first()
    )


def work_items_with_type(issue_type):
    """Every work item that has the type, archived and drafts included (not deleted ones)."""
    return Issue.objects.filter(type=issue_type)


# Turning types on


@transaction.atomic
def enable_work_item_types(project_id):
    """Turns types on for the project: makes its default type if it has none, gives that type to every work item
    without one, and sets Project.is_issue_type_enabled. Safe to call again. Returns the default type."""
    # Lock the project, so two requests turning types on at once make one default type.
    project = Project.objects.select_for_update().get(pk=project_id)
    link = (
        ProjectIssueType.objects.filter(project=project, is_default=True, issue_type__deleted_at__isnull=True)
        .select_related("issue_type")
        .first()
    )
    if link is None:
        issue_type = IssueType.objects.create(
            workspace_id=project.workspace_id,
            name=unique_name(project.id, DEFAULT_TYPE_NAME),
            logo_props=DEFAULT_LOGO,
            is_default=True,
            is_active=True,
        )
        ProjectIssueType.objects.create(
            project=project, workspace_id=project.workspace_id, issue_type=issue_type, is_default=True
        )
    else:
        issue_type = link.issue_type

    # One statement for every existing work item, intake and archived ones included. The activity doesn't list it,
    # as it doesn't list a new work item's default state.
    Issue.all_objects.filter(project=project, type__isnull=True).update(type=issue_type)
    if not project.is_issue_type_enabled:
        # update(), not save(): this runs from the project's post_save signal too.
        Project.objects.filter(pk=project.pk).update(is_issue_type_enabled=True)
    return issue_type


def unique_name(project_id, name):
    """name, or "name 2", "name 3"... when the project has a type by that name already."""
    taken = {value.lower() for value in project_types(project_id).values_list("name", flat=True)}
    candidate, number = name, 1
    while candidate.lower() in taken:
        number += 1
        candidate = f"{name} {number}"
    return candidate


# Changing types


@transaction.atomic
def make_default(issue_type, project_id):
    """Makes the type the project's default, in place of the current one."""
    ProjectIssueType.objects.filter(project_id=project_id, is_default=True).exclude(issue_type=issue_type).update(
        is_default=False
    )
    IssueType.objects.filter(project_issue_types__project_id=project_id, is_default=True).exclude(
        pk=issue_type.pk
    ).update(is_default=False)
    ProjectIssueType.objects.filter(project_id=project_id, issue_type=issue_type).update(is_default=True)
    if not issue_type.is_default:
        issue_type.is_default = True
        issue_type.save(update_fields=["is_default", "updated_at"])


@transaction.atomic
def delete_type(issue_type, project_id):
    """Soft-deletes the type and its link to the project. The caller checks it's not the default nor in use, in the
    same transaction, with the type's row locked (lock_type)."""
    ProjectIssueType.objects.filter(project_id=project_id, issue_type=issue_type).delete()
    issue_type.delete()


def lock_type(issue_type):
    """The type, read again with its row locked until the transaction ends. A work item being given the type holds a
    lock on that row until it's saved (Postgres's foreign key check), so a count made after this sees it."""
    return IssueType.objects.select_for_update().get(pk=issue_type.pk)


# Serializers


class WorkItemTypeSerializer(serializers.ModelSerializer):
    """A work item type in the shape of Plane's v1 API (developers.plane.so, Work Item Types). project_ids lists the
    projects it's linked to (one, in this edition); level is its hierarchy level, always 0 here."""

    project_ids = serializers.SerializerMethodField()
    level = serializers.SerializerMethodField()

    class Meta:
        model = IssueType
        fields = [
            "id",
            "name",
            "description",
            "logo_props",
            "is_epic",
            "is_default",
            "is_active",
            "level",
            "project_ids",
            "workspace",
            "external_source",
            "external_id",
            "created_at",
            "updated_at",
            "deleted_at",
            "created_by",
            "updated_by",
        ]
        read_only_fields = fields

    def get_project_ids(self, issue_type):
        links = getattr(issue_type, "live_project_links", None)
        if links is not None:
            return [str(link.project_id) for link in links]
        return [
            str(project_id)
            for project_id in issue_type.project_issue_types.filter(deleted_at__isnull=True).values_list(
                "project_id", flat=True
            )
        ]

    def get_level(self, issue_type):
        return int(issue_type.level or 0)


def validate_logo_props(value):
    """Plane's logo shape ({in_use: "icon"|"emoji", icon: {...}, emoji: {...}}), or {} for none."""
    if value in (None, {}):
        return {}
    if not isinstance(value, dict) or value.get("in_use") not in ("icon", "emoji"):
        raise serializers.ValidationError('logo_props must be {} or have in_use "icon" or "emoji".')
    for key in ("icon", "emoji"):
        if key in value and not isinstance(value[key], dict):
            raise serializers.ValidationError(f"logo_props.{key} must be an object.")
    return value


class WorkItemTypeWriteSerializer(serializers.Serializer):
    """What a request may set on a project's type. is_epic is accepted only as false. is_default true makes the type
    the default; false changes nothing, except on the default type, which stops being it only when another becomes it.
    A name another type of the project has is answered 409 by the views, before this runs."""

    name = serializers.CharField(max_length=255, trim_whitespace=True)
    description = serializers.CharField(allow_blank=True, required=False, trim_whitespace=False)
    logo_props = serializers.JSONField(required=False, validators=[validate_logo_props])
    is_active = serializers.BooleanField(required=False)
    is_default = serializers.BooleanField(required=False)
    is_epic = serializers.BooleanField(required=False)
    external_source = serializers.CharField(max_length=255, allow_null=True, allow_blank=True, required=False)
    external_id = serializers.CharField(max_length=255, allow_null=True, allow_blank=True, required=False)

    def __init__(self, *args, project_id, **kwargs):
        super().__init__(*args, **kwargs)
        self.project_id = project_id

    def validate_name(self, name):
        if not name:
            raise serializers.ValidationError("A work item type needs a name.")
        if name.lower() == EPIC_TYPE_NAME.lower() and not (self.instance is not None and self.instance.is_epic):
            # One type per project answers to "Epic" (what the MCP server's resolve looks for): the epic type.
            raise serializers.ValidationError(EPIC_NAME_RESERVED)
        others = project_types(self.project_id).filter(name__iexact=name)
        if self.instance is not None:
            others = others.exclude(pk=self.instance.pk)
        if others.exists():
            raise serializers.ValidationError(name_taken(name))
        return name

    def validate_is_epic(self, value):
        # A new epic type is made by turning epics on (the views do it); an existing type keeps its flag.
        if self.instance is not None and value != self.instance.is_epic:
            raise serializers.ValidationError(EPIC_FLAG_FIXED)
        return value

    def validate_is_default(self, value):
        if value is False and self.instance is not None and self.instance.is_default:
            raise serializers.ValidationError("A type stops being the default when another type becomes it.")
        return value

    def validate(self, attrs):
        issue_type = self.instance
        is_active = attrs.get("is_active", issue_type.is_active if issue_type else True)
        is_default = attrs.get("is_default") or bool(issue_type and issue_type.is_default)
        if is_default and not is_active:
            if issue_type is not None and issue_type.is_default:
                raise serializers.ValidationError({"is_active": DEFAULT_CANT_BE_INACTIVE})
            raise serializers.ValidationError({"is_default": DEFAULT_MUST_BE_ACTIVE})
        if issue_type is not None and issue_type.is_epic:
            if "name" in attrs and attrs["name"] != issue_type.name:
                raise serializers.ValidationError({"name": "The epic type's name can't be changed."})
            if attrs.get("is_default"):
                raise serializers.ValidationError({"is_default": EPIC_CANT_BE_DEFAULT})
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        project = Project.objects.get(pk=self.project_id)
        make_it_default = validated_data.pop("is_default", False)
        validated_data.pop("is_epic", None)
        issue_type = IssueType.objects.create(
            workspace_id=project.workspace_id, **{"logo_props": DEFAULT_LOGO, **validated_data}
        )
        ProjectIssueType.objects.create(project=project, workspace_id=project.workspace_id, issue_type=issue_type)
        if make_it_default:
            make_default(issue_type, project.id)
        return issue_type

    @transaction.atomic
    def update(self, issue_type, validated_data):
        make_it_default = validated_data.pop("is_default", False)
        validated_data.pop("is_epic", None)
        for field, value in validated_data.items():
            setattr(issue_type, field, value)
        issue_type.save()
        if make_it_default:
            make_default(issue_type, self.project_id)
        return issue_type


# The work item serializers' check


def check_work_item_type(issue_type, *, project_id, instance=None, attrs=None, allow_epic=True):
    """The type to store on a work item of the project, or a ValidationError. issue_type is the type the request names
    (None for none); instance is the work item being changed (None when creating); attrs are the request's other
    validated fields (for its parent). Creating without a type is left to the default (signals.py); clearing the type
    of a work item in a project with types on is refused. The epic type (allow_epic) makes the work item an epic: epics
    must be on, and an epic can't have a parent."""
    enabled = Project.objects.filter(pk=project_id, is_issue_type_enabled=True).exists()
    if issue_type is None:
        if enabled and instance is not None:
            raise serializers.ValidationError({"type_id": TYPE_REQUIRED})
        return None
    if instance is not None and instance.type_id == issue_type.id:
        # Unchanged: a work item keeps a type that was deactivated after it was given.
        return issue_type
    linked = ProjectIssueType.objects.filter(project_id=project_id, issue_type=issue_type, deleted_at__isnull=True)
    if issue_type.deleted_at is not None or not linked.exists():
        raise serializers.ValidationError({"type_id": TYPE_NOT_IN_PROJECT})
    if issue_type.is_epic:
        if not allow_epic:
            raise serializers.ValidationError({"type_id": EPIC_NOT_ALLOWED})
        if not issue_type.is_active:
            raise serializers.ValidationError({"type_id": EPICS_OFF})
        attrs = attrs or {}
        parent = attrs["parent"] if "parent" in attrs else getattr(instance, "parent", None)
        if parent is not None:
            raise serializers.ValidationError({"type_id": EPIC_CANT_BE_CHILD})
        return issue_type
    if not enabled:
        raise serializers.ValidationError({"type_id": TYPES_OFF})
    if not issue_type.is_active:
        raise serializers.ValidationError({"type_id": TYPE_INACTIVE})
    return issue_type
