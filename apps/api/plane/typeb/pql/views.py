# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Writes a saved view's filters as PQL, so a caller can fetch the view's work items with a work item list's pql.

Views made in the app keep their filters in Plane's rich filter format (rich_filters), a tree of "and", "or" and "not"
nodes over leaves such as {"state_id__in": [...]}; older views keep a flat legacy format (filters), which Plane's own
converter turns into the rich one. Every field and lookup the app's work item filters accept has a PQL equivalent.
Anything else (a field from a newer Plane, a malformed value) raises ViewFilterError rather than giving a query that
matches more or less than the view does.
"""

import re
import uuid

from plane.utils.filters.converters import LegacyToRichFiltersConverter

LOGICAL_KEYS = ("and", "or", "not")
# Rich filter field: (PQL field, kind of value).
FIELDS = {
    "assignee_id": ("assignee", "uuid"),
    "cycle_id": ("cycle", "uuid"),
    "module_id": ("module", "uuid"),
    "mention_id": ("mention", "uuid"),
    "label_id": ("label", "uuid"),
    "created_by_id": ("createdBy", "uuid"),
    "subscriber_id": ("subscriber", "uuid"),
    "state_id": ("state", "uuid"),
    "project_id": ("project", "uuid"),
    "state_group": ("stateGroup", "state_group"),
    "priority": ("priority", "priority"),
    "start_date": ("startDate", "date"),
    "target_date": ("dueDate", "date"),
    "created_at": ("createdAt", "date"),
    "updated_at": ("updatedAt", "date"),
    "is_archived": ("isArchived", "boolean"),
    "is_draft": ("isDraft", "boolean"),
}
CHOICES = {
    "priority": ("urgent", "high", "medium", "low", "none"),
    "state_group": ("backlog", "unstarted", "started", "completed", "cancelled", "triage"),
}
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ViewFilterError(ValueError):
    """The view's filters can't be written as PQL. `message` says why, for the caller."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


def view_pql(view):
    """The PQL for `view`'s filters: its rich filters, or its legacy filters if it has no rich ones. "" means none."""
    rich = view.rich_filters or {}
    if not rich and view.filters:
        rich = LegacyToRichFiltersConverter().convert(view.filters)
    return to_pql(rich)


def to_pql(node):
    """PQL for a rich filter tree. "" for an empty tree, which matches every work item."""
    return expression(node)[0]


def expression(node):
    """(PQL text, whether it joins several parts with AND or OR and so needs brackets inside another expression)."""
    if not isinstance(node, dict):
        raise ViewFilterError("The view's filters aren't in a format this edition reads.")
    logical = [key for key in node if isinstance(key, str) and key.lower() in LOGICAL_KEYS]
    if logical:
        if len(node) != 1:
            raise ViewFilterError("The view's filters mix and, or and not in one node.")
        key = logical[0]
        operator, children = key.lower(), node[key]
        if operator == "not":
            inner, _ = expression(children)
            return (f"NOT ({inner})", False) if inner else ("", False)
        if not isinstance(children, list):
            raise ViewFilterError(f"The view's \"{operator}\" filter isn't a list.")
        return join([expression(child) for child in children], operator.upper())
    return join([(condition(key, value), False) for key, value in node.items()], "AND")


def join(parts, operator):
    parts = [(text, compound) for text, compound in parts if text]
    if not parts:
        return "", False
    if len(parts) == 1:
        return parts[0]
    return f" {operator} ".join(f"({text})" if compound else text for text, compound in parts), True


def condition(key, value):
    field, _, lookup = key.partition("__")
    if field not in FIELDS:
        raise ViewFilterError(f'The view filters on "{field}", which PQL here can\'t express.')
    name, kind = FIELDS[field]
    if kind == "boolean":
        if lookup not in ("", "exact"):
            raise ViewFilterError(f'The view filters {field} by "{lookup}", which PQL here can\'t express.')
        return f"{name} = {'true' if boolean(field, value) else 'false'}"
    if kind == "date":
        if lookup in ("", "exact"):
            return f'{name} = "{date_of(field, value)}"'
        if lookup == "range":
            start, end = (date_of(field, part) for part in pair(field, value))
            return f'{name} BETWEEN "{start}" AND "{end}"'
        raise ViewFilterError(f'The view filters {field} by "{lookup}", which PQL here can\'t express.')
    if lookup in ("", "exact"):
        return f"{name} = {quoted(checked(field, kind, value))}"
    if lookup == "in":
        values = [checked(field, kind, item) for item in listed(value)]
        if not values:
            raise ViewFilterError(f"The view filters {field} by an empty list.")
        return f"{name} IN ({', '.join(quoted(item) for item in values)})"
    raise ViewFilterError(f'The view filters {field} by "{lookup}", which PQL here can\'t express.')


def quoted(text):
    # Every value is an id, a date or a fixed choice, checked first, so none holds a quote.
    return f'"{text}"'


def listed(value):
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def pair(field, value):
    parts = listed(value)
    if len(parts) != 2:
        raise ViewFilterError(f"The view's {field} range doesn't have a start and an end.")
    return parts


def checked(field, kind, value):
    text = str(value).strip()
    if kind == "uuid":
        try:
            return str(uuid.UUID(text))
        except ValueError:
            raise ViewFilterError(f'The view filters {field} by "{text}", which isn\'t an id.') from None
    if text not in CHOICES[kind]:
        raise ViewFilterError(f'The view filters {field} by "{text}", which isn\'t one of {", ".join(CHOICES[kind])}.')
    return text


def date_of(field, value):
    text = str(value).strip()[:10]
    if not DATE.match(text):
        raise ViewFilterError(f'The view filters {field} by "{value}", which isn\'t a date.')
    return text


def boolean(field, value):
    if value in (True, "true", "True", 1, "1"):
        return True
    if value in (False, "false", "False", 0, "0"):
        return False
    raise ViewFilterError(f'The view filters {field} by "{value}", which isn\'t true or false.')
