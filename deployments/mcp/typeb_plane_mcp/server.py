# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Runs Plane's official MCP server over stdio, without the tools Type B's Plane can't serve.

The server is plane-mcp-server's own, unchanged. Tools for paid-edition features this instance doesn't have are
hidden, so Claude never tries them, and the server's instructions are replaced with notes on what works here.
typeb_plane_mcp.http_server runs the same set-up over HTTP, once for the team.
"""

import os
import sys

# The server logs every tool call's arguments and results by default, and MCP clients keep server logs on disk. Keep
# work item content out of them unless someone turns it on to debug. Read when plane_mcp.server is imported.
os.environ.setdefault("LOG_PAYLOADS", "false")

from plane_mcp.server import get_stdio_mcp  # noqa: E402

# Tools whose endpoints this instance doesn't have (checked against its v1 API routes). Hidden tools can't be called.
UNAVAILABLE_TOOLS = frozenset(
    {
        "collection",
        "customer",
        "customer_property",
        "customer_request",
        "dashboard",
        "initiative",
        "milestone",
        "release",
        "release_label",
        "release_tag",
        "workitem_property",
        "workitem_subscriber",
        "workspace",
    }
)

INSTRUCTIONS = """
## This Plane instance

Type B's Plane: Plane's Community Edition with some paid-edition API features added. Tools for features it doesn't
have are hidden. Notes on the tools that remain:

- pql works on workitem list, list_archived and count, and on cycle and module list_workitems; call
  get_pql_reference first. Milestones, teamspaces and custom properties (cf[...]) can't be used in pql. type = "<type
  id>" finds work items of a type, isEpic() finds epics.
- page: project pages only, so always pass project_id; set_collection isn't available. Attaching pages to work items
  works.
- page update replaces the whole body with the description_html you send, and people with the page open see it at
  once. Retrieve the page right before updating it and send back all of it, changed where needed. Anything typed in
  between is lost, so don't hold a copy across other work, and say so if the user is editing the page right now.
- state: pass project_id; there are no workspace-level states.
- member: me, list_workspace, list_project, list_roles and retrieve_role work. Roles are Admin, Member and Guest, in
  both the workspace and project namespaces. Adding or removing project members and changing roles happen in the app.
- project: worklog_summary gives each work item's total time as [{issue_id, duration}], with duration in minutes
  (not seconds), for the work items with time logged. get_features says which features a project has on.
  update_features is for project admins: it turns modules, cycles, views, pages, intakes and epics on or off, and
  work_item_types on (never off). workflows, parallel_cycles and project_updates aren't available.
- project_estimate: any project member can retrieve and list_points, which is what setting a work item's estimate
  needs. Everything else (create, update, delete, link and the point actions) is for project admins, as in the app's
  project settings. A time estimate's values are whole minutes, so "90" is 1h 30m: convert hours to minutes when
  creating points, and show values as hours and minutes. The estimate totals of a cycle or module in a project with a
  time estimate are minutes too. create makes an estimate without values that the project doesn't use yet: add values
  with create_points, then link it.
- workitem_type: types are kept per project, so always pass project_id; without it, and for import_to_project, the
  answer is that types are kept per project. A project has types only once they're on (a project admin turns them on
  in Project settings > Work item types, or with project update_features work_item_types=true); it can't be undone,
  and every work item then has a type. A new work item gets the project's default type unless you pass type_id, which
  must be an active type of the project. Anyone in the project can list and retrieve types; create, update and delete
  are for project admins. delete refuses the default type and any type work items still have: deactivate it
  (is_active=false) instead. resolve returns the type with exactly that name; if there's none it creates it, and turns
  types on for the project when they're off, so resolve only names the user asked for and say what it changed.
- Epics: there are no epic tools; an epic is a work item whose type is the project's epic type, named "Epic".
  1. Check `project get_features`: epics must be on. If they're off, ask; a project admin turns them on (Project
     settings > Work item types, or update_features epics=true). Epics don't need work item types to be on.
  2. type = `workitem_type resolve` with project_id and name="Epic"; type.id is the type_id. (With epics off, resolve
     would turn them on, and work item types too, so check first.)
  3. Create: `workitem create` with project_id, type_id=type.id, name=... An epic can't have a parent.
  4. List: `workitem list` with project_id and pql='type = "<type id>"' (or pql='isEpic()').
  5. Add a work item to an epic: `workitem update` with parent=<epic id>; take it out with parent cleared. An epic's
     work items are its children; epics can't be children.
  6. List an epic's work items: `workitem list` with pql='childOf("<EPIC-IDENTIFIER>")', using the epic's identifier
     (e.g. "PROJ-12") from `workitem retrieve`.
  Deleting an epic keeps its work items, without a parent.
- work_log: time spent on a work item, in minutes. Only where the project has time tracking on (a project admin turns
  it on in Project settings > Features > Time tracking); elsewhere the calls fail with "not enabled for this project".
  A log is always the signed-in person's own and is dated today. Guests can't log time; people change and delete only
  their own logs, project admins anyone's.
- intake update with status (accept, decline, snooze, mark duplicate): project and workspace admins only. Accepting
  moves the work item into the project's default state.
- template: work item templates only (kind workitem); page and project templates aren't available. A template
  belongs to a project, so pass project_id to create one. Listing without project_id gives the templates of every
  project you're in, each with its project; update and delete work with or without project_id. Project admins create,
  update and delete templates, members list them, guests can't see them. template_data is the work item it starts:
  name, description_html, priority (urgent, high, medium, low or none), state and estimate_point (one id each), and
  labels, assignees and modules (lists of ids). update merges the template_data keys you pass. Listing leaves out
  references that no longer exist, such as a deleted label. To make a work item from a template, list it and pass its
  values to workitem create.
- view: read-only, list and retrieve. Views are made and changed in the app, so create, update and delete fail. A
  view's pql_filters.stripped is its filters as PQL: pass it to workitem list, with the view's project_id for a
  project view or without one for a workspace view ("" means no filter). If pql_filters is null, pql_filters_error
  says why.
- workitem_relation: the six dependency types, plus three built-in relation definitions (relates to, duplicate of,
  implements / implemented by). create_definition, update_definition and delete_definition aren't available. Two work
  items can have only one relation: to change it, delete the current one (is_dependency says which kind) first. pql
  finds related work items too: blockedBy(), blocks(), duplicateOf(), linkedTo().

Work items always belong to a project; ask which if one isn't named.
"""

REQUIRED_SETTINGS = ("PLANE_BASE_URL", "PLANE_API_KEY", "PLANE_WORKSPACE_SLUG")


def configure(server):
    """Applies this instance's instructions and hides the tools it can't serve."""
    server.instructions = INSTRUCTIONS
    server.disable(names=set(UNAVAILABLE_TOOLS))
    return server


def build_server():
    return configure(get_stdio_mcp())


def check_settings():
    missing = [name for name in REQUIRED_SETTINGS if not os.getenv(name)]
    if missing:
        # PLANE_BASE_URL is required too: the server would otherwise send the API key to Plane's cloud.
        sys.exit(f"Set {', '.join(missing)}. See deployments/mcp/README.md in Type-B-Digital/plane.")


def main():
    check_settings()
    build_server().run()


if __name__ == "__main__":
    main()
