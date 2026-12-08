# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Work item templates: the rules on who manages and uses them, what template_data holds, and their serializers.
Shared by the v1 API (plane/typeb/api/work_item_templates.py) and the web app's endpoints
(plane/typeb/app/work_item_templates.py).

Who does what, from Plane's permissions matrix:
- Project admins create, change and delete a project's templates. A workspace admin in the project counts as a project
  admin, as everywhere else in the app.
- Project admins and members see the templates and use them when creating work items. Guests don't see them.

template_data is the work item a template starts, in the shape of Plane's v2 template_data:
    {"name": "", "description_html": "", "priority": "none", "state": {}, "type": {}, "assignees": [],
     "labels": [], "modules": [], "properties": []}
plus our "estimate_point": {}. References are objects with an id ({"id": "<uuid>"}). Writes also take bare ids and
the work item field names (state_id, label_ids, assignee_ids, module_ids, type_id, estimate_point_id), and must name
things that exist in the project. Reads leave out what no longer does (a deleted label, a member who left, a point of
an estimate the project no longer uses) and add each reference's name, so using a template skips what's gone.
"""

# Python imports
import uuid

# Django imports
from django.db.models import F
from django.utils.html import strip_tags

# Third party imports
from rest_framework import serializers

# Module imports
from plane.app.permissions import ROLE
from plane.db.models import EstimatePoint, Label, Module, ProjectMember, State, WorkspaceMember
from plane.db.models.issue_type import ProjectIssueType
from plane.typeb.models import WorkItemTemplate
from plane.utils.content_validator import validate_html_content

TEMPLATE_TYPE = "workitem"
ADMIN, MEMBER, GUEST = "admin", "member", "guest"

ONLY_ADMINS_MANAGE = "Only project admins can create, change or delete work item templates."
GUESTS_CANNOT_USE = "Guests can't use work item templates. Ask a project admin to make you a member."
PROJECT_REQUIRED = (
    "Work item templates belong to a project here, so create them in one (pass project_id). Listing without a "
    "project lists the templates of every project you're in."
)
NAME_TAKEN = "The project already has a template with this name."
NO_PROPERTIES = "Custom properties aren't available on this Plane, so a template can't set them."

PRIORITIES = ("urgent", "high", "medium", "low", "none")
# References to one thing each, and to several.
SINGLE = ("state", "type", "estimate_point")
MANY = ("assignees", "labels", "modules")
FIELDS = ("name", "description_html", "priority", *SINGLE, *MANY, "properties")
# The work item field names a write may use instead.
ALIASES = {
    "state_id": "state",
    "type_id": "type",
    "estimate_point_id": "estimate_point",
    "assignee_ids": "assignees",
    "label_ids": "labels",
    "module_ids": "modules",
}
NAME_MAX_LENGTH = 255


def empty_template_data():
    return {
        "name": "",
        "description_html": "",
        "priority": "none",
        **{key: {} for key in SINGLE},
        **{key: [] for key in MANY},
        "properties": [],
    }


# Who may do what.


def template_role(user, slug, project_id):
    """ADMIN, MEMBER or GUEST in the project, or None if the user isn't in it. A workspace admin who is in the project
    at any role is an ADMIN, as in plane.app.permissions.allow_permission."""
    role = (
        ProjectMember.objects.filter(workspace__slug=slug, project_id=project_id, member=user, is_active=True)
        .values_list("role", flat=True)
        .first()
    )
    if role is None:
        return None
    if role == ROLE.ADMIN.value or is_workspace_admin(user, slug):
        return ADMIN
    return MEMBER if role == ROLE.MEMBER.value else GUEST


def is_workspace_admin(user, slug):
    return WorkspaceMember.objects.filter(
        workspace__slug=slug, member=user, role=ROLE.ADMIN.value, is_active=True
    ).exists()


def can_use(role):
    return role in (ADMIN, MEMBER)


def can_manage(role):
    return role == ADMIN


def usable_project_ids(user, slug):
    """The workspace's unarchived projects whose templates the user may see and use."""
    memberships = ProjectMember.objects.filter(
        workspace__slug=slug, member=user, is_active=True, project__archived_at__isnull=True
    )
    if not is_workspace_admin(user, slug):
        memberships = memberships.filter(role__in=(ROLE.ADMIN.value, ROLE.MEMBER.value))
    return memberships.values_list("project_id", flat=True)


# What a template may refer to. Each lookup yields (project_id, id, details) for the given ids that a work item in
# those projects can use now.


def _states(project_ids, ids):
    # The default manager leaves out intake's triage states, where work items aren't created.
    rows = State.objects.filter(project_id__in=project_ids, id__in=ids).values(
        "id", "project_id", "name", "group", "color"
    )
    for row in rows:
        yield row["project_id"], row["id"], {"name": row["name"], "group": row["group"], "color": row["color"]}


def _types(project_ids, ids):
    """Plane keeps work item types in db.IssueType, enabled per project by db.ProjectIssueType. A project without
    types turned on has none to name, and an epic's type isn't one a template's work item can take."""
    rows = ProjectIssueType.objects.filter(
        project_id__in=project_ids,
        project__is_issue_type_enabled=True,
        issue_type_id__in=ids,
        issue_type__is_active=True,
        issue_type__is_epic=False,
        issue_type__deleted_at__isnull=True,
    ).values("project_id", "issue_type_id", "issue_type__name")
    for row in rows:
        yield row["project_id"], row["issue_type_id"], {"name": row["issue_type__name"]}


def _estimate_points(project_ids, ids):
    """Points of the estimate the project uses now."""
    rows = EstimatePoint.objects.filter(
        project_id__in=project_ids, id__in=ids, estimate_id=F("project__estimate_id")
    ).values("id", "project_id", "value")
    for row in rows:
        yield row["project_id"], row["id"], {"value": row["value"]}


def _assignees(project_ids, ids):
    """Active project admins and members, whom work items can be assigned to."""
    rows = ProjectMember.objects.filter(
        project_id__in=project_ids,
        member_id__in=ids,
        is_active=True,
        role__gte=ROLE.MEMBER.value,
        member__is_active=True,
    ).values("project_id", "member_id", "member__display_name")
    for row in rows:
        yield row["project_id"], row["member_id"], {"display_name": row["member__display_name"]}


def _labels(project_ids, ids):
    rows = Label.objects.filter(project_id__in=project_ids, id__in=ids).values("id", "project_id", "name", "color")
    for row in rows:
        yield row["project_id"], row["id"], {"name": row["name"], "color": row["color"]}


def _modules(project_ids, ids):
    rows = Module.objects.filter(project_id__in=project_ids, id__in=ids, archived_at__isnull=True).values(
        "id", "project_id", "name"
    )
    for row in rows:
        yield row["project_id"], row["id"], {"name": row["name"]}


LOOKUPS = {
    "state": _states,
    "type": _types,
    "estimate_point": _estimate_points,
    "assignees": _assignees,
    "labels": _labels,
    "modules": _modules,
}


def _uuid(value):
    """The id in a reference (a bare id or {"id": ...}) as a string, or None if it isn't a UUID."""
    if isinstance(value, dict):
        value = value.get("id")
    try:
        return str(uuid.UUID(str(value)))
    except (TypeError, ValueError, AttributeError):
        return None


def _referenced_ids(data, kind):
    value = data.get(kind)
    values = value if isinstance(value, list) else [value]
    return [ref for ref in (_uuid(item) for item in values if item) if ref]


def existing(kind, project_ids, ids):
    """{(project_id, id): {"id", ...details}} for the ids that exist now, as strings."""
    if not ids:
        return {}
    return {
        (str(project_id), str(ref)): {"id": str(ref), **details}
        for project_id, ref, details in LOOKUPS[kind](project_ids, ids)
    }


# Reading.


def resolve(templates):
    """{template id: template_data} with every key present, the references that still exist, and their names."""
    templates = list(templates)
    project_ids = {template.project_id for template in templates}
    found = {
        kind: existing(
            kind, project_ids, {ref for template in templates for ref in _referenced_ids(template.template_data, kind)}
        )
        for kind in LOOKUPS
    }
    resolved = {}
    for template in templates:
        stored, project_id = template.template_data or {}, str(template.project_id)
        data = {**empty_template_data(), **{key: stored[key] for key in ("name", "description_html") if key in stored}}
        if stored.get("priority") in PRIORITIES:
            data["priority"] = stored["priority"]
        for kind in SINGLE:
            ids = _referenced_ids(stored, kind)
            data[kind] = found[kind].get((project_id, ids[0]), {}) if ids else {}
        for kind in MANY:
            refs = [(project_id, ref) for ref in _referenced_ids(stored, kind)]
            data[kind] = [found[kind][ref] for ref in refs if ref in found[kind]]
        resolved[template.id] = data
    return resolved


class WorkItemTemplateSerializer(serializers.ModelSerializer):
    """A template as Plane's work item template API returns it: id, name, short_description, template_type,
    template_data, project and workspace."""

    template_type = serializers.SerializerMethodField()
    template_data = serializers.SerializerMethodField()
    project = serializers.UUIDField(source="project_id", read_only=True)
    workspace = serializers.UUIDField(source="workspace_id", read_only=True)
    created_by = serializers.UUIDField(source="created_by_id", read_only=True)
    updated_by = serializers.UUIDField(source="updated_by_id", read_only=True)

    class Meta:
        model = WorkItemTemplate
        fields = [
            "id",
            "name",
            "short_description",
            "template_type",
            "template_data",
            "project",
            "workspace",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_template_type(self, obj) -> str:
        return TEMPLATE_TYPE

    def get_template_data(self, obj) -> dict:
        resolved = self.context.get("resolved") or resolve([obj])
        return resolved[obj.id]


def serialized(templates):
    """Templates as a plain array, the shape Plane's SDK reads for both its workspace and project lists."""
    templates = list(templates)
    return WorkItemTemplateSerializer(templates, many=True, context={"resolved": resolve(templates)}).data


# Writing.


def clean_template_data(value, project_id):
    """template_data as sent, checked and in the stored shape. Only the keys sent; the caller merges them."""
    if not isinstance(value, dict):
        raise serializers.ValidationError("template_data must be a JSON object.")
    data = {}
    for key, item in value.items():
        field = ALIASES.get(key, key)
        if field not in FIELDS:
            raise serializers.ValidationError(f"Unknown template_data key {key!r}. Use: {', '.join(FIELDS)}.")
        if field in data:
            raise serializers.ValidationError(f"template_data sets {field} twice.")
        data[field] = item

    cleaned = {}
    if "name" in data:
        name = data["name"] or ""
        if not isinstance(name, str):
            raise serializers.ValidationError("template_data name must be text.")
        if len(name) > NAME_MAX_LENGTH:
            raise serializers.ValidationError(f"template_data name can be at most {NAME_MAX_LENGTH} characters.")
        # As typed: a title such as "Bug: " is meant to be finished in the form.
        cleaned["name"] = name
    if "description_html" in data:
        html = data["description_html"] or ""
        if not isinstance(html, str):
            raise serializers.ValidationError("template_data description_html must be HTML text.")
        is_valid, message, sanitized = validate_html_content(html)
        if not is_valid:
            raise serializers.ValidationError(f"template_data description_html: {message}")
        cleaned["description_html"] = sanitized if sanitized is not None else html
    if "priority" in data:
        priority = data["priority"] or "none"
        if priority not in PRIORITIES:
            raise serializers.ValidationError(f"template_data priority must be one of: {', '.join(PRIORITIES)}.")
        cleaned["priority"] = priority
    if data.get("properties"):
        raise serializers.ValidationError(NO_PROPERTIES)
    if "properties" in data:
        cleaned["properties"] = []

    for kind in SINGLE + MANY:
        if kind not in data:
            continue
        cleaned[kind] = _clean_references(kind, data[kind], project_id)
    return cleaned


def _clean_references(kind, value, project_id):
    many = kind in MANY
    if value in (None, "", {}, []):
        return [] if many else {}
    if many and not isinstance(value, list):
        raise serializers.ValidationError(f"template_data {kind} must be a list of ids.")
    if not many and isinstance(value, list):
        raise serializers.ValidationError(f"template_data {kind} must be one id.")
    items = value if many else [value]
    ids = []
    for item in items:
        ref = _uuid(item)
        if ref is None:
            raise serializers.ValidationError(f"template_data {kind}: {item!r} isn't an id.")
        if ref not in ids:
            ids.append(ref)
    found = existing(kind, [project_id], ids)
    missing = [ref for ref in ids if (str(project_id), ref) not in found]
    if missing:
        raise serializers.ValidationError(
            f"template_data {kind}: {', '.join(missing)} can't be used in this project's work items."
        )
    references = [{"id": ref} for ref in ids]
    return references if many else references[0]


class WorkItemTemplateWriteSerializer(serializers.ModelSerializer):
    """Creates a template in the project in context["project_id"], or changes one. A change to template_data merges
    the keys sent into what's there."""

    short_description = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    template_data = serializers.JSONField(required=False)

    class Meta:
        model = WorkItemTemplate
        fields = ["name", "short_description", "template_data"]

    def to_internal_value(self, data):
        # Plane's workspace-level template payloads send the summary as description_html (the SDK, and so the MCP
        # server's template tool without a project, does): take it as short_description, as text.
        if hasattr(data, "get") and "short_description" not in data and data.get("description_html") is not None:
            data = {**data, "short_description": strip_tags(str(data["description_html"])).strip()}
        return super().to_internal_value(data)

    def validate_name(self, value):
        name = value.strip()
        if not name:
            raise serializers.ValidationError("A template needs a name.")
        taken = WorkItemTemplate.objects.filter(project_id=self.context["project_id"], name__iexact=name)
        if self.instance:
            taken = taken.exclude(pk=self.instance.pk)
        if taken.exists():
            raise serializers.ValidationError(NAME_TAKEN)
        return name

    def validate_short_description(self, value):
        return value or ""

    def validate_template_data(self, value):
        return clean_template_data(value, self.context["project_id"])

    def create(self, validated_data):
        template_data = {**empty_template_data(), **validated_data.pop("template_data", {})}
        return WorkItemTemplate.objects.create(
            project_id=self.context["project_id"], template_data=template_data, **validated_data
        )

    def update(self, instance, validated_data):
        if "template_data" in validated_data:
            validated_data["template_data"] = {
                **empty_template_data(),
                **(instance.template_data or {}),
                **validated_data["template_data"],
            }
        return super().update(instance, validated_data)
