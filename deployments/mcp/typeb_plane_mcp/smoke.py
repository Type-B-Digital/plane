# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Checks the MCP server against a Plane instance, calling each tool action Claude relies on through the MCP layer.

It reads across the workspace and writes only in the project named by SMOKE_PROJECT_ID: a label, five work items (one
an epic), an intake request, a page, a cycle, a module, a work log, a work item type and a work item template, each
named "MCP smoke test <time>", all deleted again at the end. Run it against staging after each deploy, with an API
key for a project member:

    PLANE_BASE_URL=... PLANE_API_KEY=... PLANE_WORKSPACE_SLUG=... SMOKE_PROJECT_ID=... typeb-plane-mcp-smoke

By default it runs the server in-process, as the stdio set-up does. With SMOKE_MCP_URL, such as
https://plane.example.com/mcp, it checks the team's shared server instead, sending only the API key, like Claude Code,
and also checks the documents OAuth clients read to find its sign-in.

It prints one line per check and exits non-zero if any failed.
"""

import asyncio
import json
import os
import sys
import time
from datetime import date, timedelta
from urllib.parse import urlsplit

import httpx
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

from typeb_plane_mcp.server import UNAVAILABLE_TOOLS, build_server, check_settings


class Failed(Exception):
    pass


# Skipped, not failed: a feature switched off on the smoke test's project (Project settings > Features), such as intake
# or time tracking, and intake triage when the API key's user isn't a project admin.
SKIPPED = {
    "not enabled for this project": "the feature is switched off on this project",
    "Only project admins": "only project admins can do this, and the API key's user isn't one",
    "Guests can't use": "guests can't use templates, and the API key's user is one",
    "Estimate not found": "the project has no estimate",
    "Work item types are off": "work item types are off on this project",
    "Epics are off": "epics are off on this project",
}
# Skipped where a check says so: Plane's answer to a project member for what only project admins may do.
ADMINS_ONLY = {"required permissions": "only project admins can do this, and the API key's user isn't one"}


def payload(result):
    """A tool result as plain data."""
    content = result.structured_content
    if content is not None:
        return content["result"] if set(content) == {"result"} else content
    text = "".join(getattr(block, "text", "") for block in result.content)
    try:
        return json.loads(text)
    except ValueError:
        return text


def rows(data):
    return data["results"] if isinstance(data, dict) and "results" in data else data


class Smoke:
    def __init__(self, client, project_id):
        self.client = client
        self.project_id = project_id
        self.tag = f"MCP smoke test {time.strftime('%Y-%m-%d %H:%M:%S')}"
        self.passed = 0
        self.failed = 0
        self.cleanup = []

    async def call(self, tool, action=None, **arguments):
        if action:
            arguments = {"action": action, **arguments}
        result = await self.client.call_tool(tool, arguments, raise_on_error=False)
        data = payload(result)
        if result.is_error and "429" in str(data):
            # Plane allows API_KEY_RATE_LIMIT requests a minute per key (60 by default); a run makes about 90.
            print("wait  rate limited, retrying in a minute")
            await asyncio.sleep(61)
            result = await self.client.call_tool(tool, arguments, raise_on_error=False)
            data = payload(result)
        if result.is_error or (isinstance(data, str) and data.startswith("Error")):
            raise Failed(str(data)[:300])
        return data

    async def check(self, name, step, skip=None):
        try:
            value = await step()
        except Exception as e:
            markers = {**SKIPPED, **(skip or {})}
            reason = next((reason for marker, reason in markers.items() if marker in str(e)), None)
            if reason:
                print(f"skip  {name}: {reason}")
                return None
            self.failed += 1
            print(f"FAIL  {name}: {e}")
            return None
        self.passed += 1
        print(f"ok    {name}")
        return value

    async def project(self, tool, action, **arguments):
        return await self.call(tool, action, project_id=self.project_id, **arguments)

    async def finds_only(self, tool, action, work_item_id, identifier, **arguments):
        """pql for the work item lists just it, and pql for a work item that doesn't exist lists nothing.

        The second query is what shows pql was applied: a server that ignores pql returns the whole list, and in a
        new cycle, module or project that can be just this work item.
        """
        found = rows(await self.project(tool, action, pql=f'id = "{identifier}"', **arguments))
        if [row["id"] for row in found] != [work_item_id]:
            raise Failed(f"expected only {identifier}, got {len(found)} work items")
        # Work item numbers start at 1, so number 0 never exists.
        missing = f"{identifier.rpartition('-')[0]}-0"
        found = rows(await self.project(tool, action, pql=f'id = "{missing}"', **arguments))
        if found:
            raise Failed(f'pql id = "{missing}" listed {len(found)} work items, so pql was ignored')

    async def run(self):
        async def listing():
            names = {tool.name for tool in await self.client.list_tools()}
            if names & UNAVAILABLE_TOOLS:
                raise Failed(f"hidden tools listed: {sorted(names & UNAVAILABLE_TOOLS)}")
            return names

        await self.check("tools: unavailable ones are hidden", listing)
        me = await self.check("member me", lambda: self.call("member", "me"))
        await self.check("member list_workspace", lambda: self.call("member", "list_workspace"))
        await self.check("member list_project", lambda: self.project("member", "list_project"))
        roles = await self.check("member list_roles", lambda: self.call("member", "list_roles"))
        if roles:
            await self.check(
                "member retrieve_role", lambda: self.call("member", "retrieve_role", role_id=rows(roles)[0]["id"])
            )
        await self.check("project list", lambda: self.call("project", "list"))
        project = await self.check("project retrieve", lambda: self.project("project", "retrieve"))
        states = rows(await self.check("state list", lambda: self.project("state", "list")) or [])
        for action in ("label", "cycle", "module", "intake", "page"):
            await self.check(f"{action} list", lambda action=action: self.project(action, "list"))
        await self.check("project get_features", lambda: self.project("project", "get_features"))
        await self.views()
        await self.estimates()
        await self.check("get_pql_reference", lambda: self.call("get_pql_reference", detail="brief"))

        await self.check("workitem list", lambda: self.project("workitem", "list"))
        await self.check(
            "workitem list with pql", lambda: self.project("workitem", "list", pql="stateGroup IN openStates()")
        )
        await self.check(
            "workitem list across the workspace", lambda: self.call("workitem", "list", pql="assignee = currentUser()")
        )
        await self.check("workitem count by priority", lambda: self.project("workitem", "count", group_by="priority"))
        await self.check("workitem list_archived", lambda: self.project("workitem", "list_archived"))
        await self.check("workitem search", lambda: self.call("workitem", "search", query="smoke"))

        async def invalid_pql():
            answer = await self.project("workitem", "list", pql="priority = high")
            if not (isinstance(answer, dict) and answer.get("failed_pql") and answer.get("pql_reference")):
                raise Failed(f"expected a correction prompt, got {str(answer)[:200]}")

        await self.check("workitem list with invalid pql returns a correction", invalid_pql)

        if not (me and project):
            return
        await self.writes(me, project, states)

    async def views(self):
        project_views = await self.check("view list for the project", lambda: self.project("view", "list"))
        await self.check("view list for the workspace", lambda: self.call("view", "list"))

        async def first_view():
            found = await self.project("view", "retrieve", view_id=project_views[0]["id"])
            if "pql_filters" not in found:
                raise Failed("the view has no pql_filters")

        if project_views:
            await self.check("view retrieve has its filters as pql", first_view)

        async def refused():
            try:
                await self.project("view", "create", name=self.tag)
            except Failed as error:
                if "read-only" in str(error):
                    return
                raise
            raise Failed("creating a view should be refused: views are read-only here")

        await self.check("view create is refused", refused)

    async def estimates(self):
        """Read-only: the project's estimate and its values. Changing an estimate is for project admins."""
        estimate = await self.check("project_estimate retrieve", lambda: self.project("project_estimate", "retrieve"))
        if estimate:
            await self.check(
                "project_estimate list_points",
                lambda: self.project("project_estimate", "list_points", estimate_id=estimate["id"]),
            )

    async def writes(self, me, project, states):
        label = await self.check("label create", lambda: self.project("label", "create", name=self.tag))
        if label:
            self.cleanup.append(("label delete", lambda: self.project("label", "delete", label_id=label["id"])))

        work_item = await self.check(
            "workitem create",
            lambda: self.project(
                "workitem", "create", name=self.tag, priority="low", labels=[label["id"]] if label else []
            ),
        )
        if not work_item:
            return
        work_item_id = work_item["id"]
        self.cleanup.append(("workitem delete", lambda: self.project("workitem", "delete", workitem_id=work_item_id)))
        identifier = f"{project['identifier']}-{work_item['sequence_id']}"

        await self.check("workitem retrieve", lambda: self.project("workitem", "retrieve", workitem_id=work_item_id))
        await self.check(
            "workitem retrieve_by_identifier",
            lambda: self.call("workitem", "retrieve_by_identifier", workitem_identifier=identifier),
        )
        await self.check(
            "workitem list finds it by pql",
            lambda: self.finds_only("workitem", "list", work_item_id, identifier),
        )
        await self.check(
            "workitem update",
            lambda: self.project("workitem", "update", workitem_id=work_item_id, priority="high"),
        )
        await self.check(
            "workitem manage_assignee",
            lambda: self.project("workitem", "manage_assignee", workitem_id=work_item_id, add_user_id=me["id"]),
        )
        if label:
            await self.check(
                "workitem manage_label",
                lambda: self.project("workitem", "manage_label", workitem_id=work_item_id, remove_label_id=label["id"]),
            )

        comment = await self.check(
            "workitem_comment create",
            lambda: self.project(
                "workitem_comment", "create", workitem_id=work_item_id, comment_html="<p>Smoke test comment</p>"
            ),
        )
        await self.check(
            "workitem_comment list", lambda: self.project("workitem_comment", "list", workitem_id=work_item_id)
        )
        if comment:
            await self.check(
                "workitem_comment delete",
                lambda: self.project("workitem_comment", "delete", workitem_id=work_item_id, comment_id=comment["id"]),
            )
        link = await self.check(
            "workitem_link create",
            lambda: self.project(
                "workitem_link", "create", workitem_id=work_item_id, url="https://example.com/smoke", title=self.tag
            ),
        )
        await self.check("workitem_link list", lambda: self.project("workitem_link", "list", workitem_id=work_item_id))
        if link:
            await self.check(
                "workitem_link delete",
                lambda: self.project("workitem_link", "delete", workitem_id=work_item_id, link_id=link["id"]),
            )
        await self.check(
            "workitem_activity list", lambda: self.project("workitem_activity", "list", workitem_id=work_item_id)
        )
        await self.check(
            "workitem_attachment list", lambda: self.project("workitem_attachment", "list", workitem_id=work_item_id)
        )

        await self.work_logs(work_item_id)
        await self.work_item_types()
        await self.epics(project)
        await self.templates(label)
        await self.pages(work_item_id)
        await self.relations(work_item_id, identifier)
        await self.intake_triage()
        await self.cycles_and_modules(work_item_id, identifier, me)
        await self.archive(work_item_id, identifier, states)

    async def work_logs(self, work_item_id):
        """Logs time on the work item, changes it, finds it in the project's totals and deletes it. Deleting the work
        item at the end would remove a log left behind."""

        async def work_log(action, **arguments):
            return await self.project("work_log", action, workitem_id=work_item_id, **arguments)

        created = await self.check("work_log create", lambda: work_log("create", duration=30, description=self.tag))
        if not created:
            return
        log_id = created["id"]

        async def listed():
            found = [row["id"] for row in rows(await work_log("list"))]
            if found != [log_id]:
                raise Failed(f"expected only the new work log, got {len(found)}")

        async def updated():
            changed = await work_log("update", work_log_id=log_id, duration=45)
            if changed.get("duration") != 45:
                raise Failed(f"expected 45 minutes, got {changed.get('duration')}")

        async def in_the_totals():
            totals = {
                row["issue_id"]: row["duration"] for row in rows(await self.project("project", "worklog_summary"))
            }
            if totals.get(work_item_id) != 45:
                raise Failed(f"expected the work item's total to be 45 minutes, got {totals.get(work_item_id)}")

        await self.check("work_log list", listed)
        await self.check("work_log update", updated)
        await self.check("project worklog_summary", in_the_totals)
        await self.check("work_log delete", lambda: work_log("delete", work_log_id=log_id))

    async def work_item_types(self):
        """Lists the project's types, resolves its default one by name, then (with an admin's key) creates a type,
        changes it, creates a work item of that type and finds it by pql. Skipped where the project has types off."""

        async def workitem_type(action, **arguments):
            return await self.project("workitem_type", action, **arguments)

        async def listed():
            found = rows(await workitem_type("list"))
            if not found:
                raise Failed("Work item types are off: the project has no types")
            default = next((row for row in found if row.get("is_default")), None)
            if default is None:
                raise Failed("the project has types but none is the default")
            return default

        default = await self.check("workitem_type list", listed)
        if not default:
            return

        async def resolved():
            found = await workitem_type("resolve", name=default["name"])
            if found["id"] != default["id"]:
                raise Failed(f"resolve gave {found['id']}, not the default type {default['id']}")

        async def per_project():
            answer = await self.client.call_tool("workitem_type", {"action": "list"}, raise_on_error=False)
            if "per project" not in str(payload(answer)):
                raise Failed(f"expected to be told types are kept per project, got {str(payload(answer))[:200]}")

        await self.check("workitem_type resolve finds the default type", resolved)
        await self.check("workitem_type list without a project says types are per project", per_project)

        created = await self.check(
            "workitem_type create", lambda: workitem_type("create", name=self.tag), skip=ADMINS_ONLY
        )
        if not created:
            return
        type_id = created["id"]
        # Cleaned up after the work item below: a type work items still have can't be deleted.
        self.cleanup.append(("workitem_type delete", lambda: workitem_type("delete", workitem_type_id=type_id)))
        await self.check("workitem_type retrieve", lambda: workitem_type("retrieve", workitem_type_id=type_id))

        async def updated():
            changed = await workitem_type("update", workitem_type_id=type_id, description="Smoke test type")
            if changed.get("description") != "Smoke test type":
                raise Failed(f"description is {changed.get('description')!r}")

        await self.check("workitem_type update", updated)
        work_item = await self.check(
            "workitem create with a type_id",
            lambda: self.project("workitem", "create", name=self.tag, type_id=type_id),
        )
        if not work_item:
            return
        self.cleanup.append(
            ("workitem delete (typed)", lambda: self.project("workitem", "delete", workitem_id=work_item["id"]))
        )

        async def found_by_type():
            found = [row["id"] for row in rows(await self.project("workitem", "list", pql=f'type = "{type_id}"'))]
            if found != [work_item["id"]]:
                raise Failed(f"expected only the typed work item, got {len(found)}")

        await self.check("workitem list finds it by type", found_by_type)

    async def epics(self, project):
        """The epic recipe in the server's instructions: resolve the "Epic" type, create an epic, give it a work item,
        and find both with pql. Skipped where the project has epics off."""

        async def epic_type():
            features = await self.project("project", "get_features")
            if not features.get("epics"):
                raise Failed("Epics are off: get_features says epics is false")
            found = await self.project("workitem_type", "resolve", name="Epic")
            if not found.get("is_epic"):
                raise Failed(f"resolve name=Epic gave a type that isn't the epic type: {found.get('id')}")
            return found

        epic_type_found = await self.check("workitem_type resolve name=Epic gives the epic type", epic_type)
        if not epic_type_found:
            return
        type_id = epic_type_found["id"]
        epic = await self.check(
            "workitem create an epic",
            lambda: self.project("workitem", "create", name=f"{self.tag} epic", type_id=type_id),
        )
        if not epic:
            return
        self.cleanup.append(
            ("workitem delete (epic)", lambda: self.project("workitem", "delete", workitem_id=epic["id"]))
        )
        child = await self.check(
            "workitem create in the epic",
            lambda: self.project("workitem", "create", name=f"{self.tag} epic child", parent=epic["id"]),
        )
        if child:
            self.cleanup.append(
                ("workitem delete (epic child)", lambda: self.project("workitem", "delete", workitem_id=child["id"]))
            )

        async def listed_by_type():
            found = [row["id"] for row in rows(await self.project("workitem", "list", pql=f'type = "{type_id}"'))]
            if epic["id"] not in found:
                raise Failed("the epic isn't listed by its type")

        async def listed_by_is_epic():
            found = [row["id"] for row in rows(await self.project("workitem", "list", pql="isEpic()"))]
            if epic["id"] not in found or (child and child["id"] in found):
                raise Failed("isEpic() should list the epic and not its work item")

        async def children():
            identifier = f"{project['identifier']}-{epic['sequence_id']}"
            found = [row["id"] for row in rows(await self.project("workitem", "list", pql=f'childOf("{identifier}")'))]
            if found != [child["id"]]:
                raise Failed(f"expected only the epic's work item, got {len(found)}")

        await self.check("workitem list finds the epic by type", listed_by_type)
        await self.check("workitem list finds it with isEpic()", listed_by_is_epic)
        if child:
            await self.check("workitem list finds the epic's work item with childOf()", children)

    async def templates(self, label):
        """Lists work item templates in the project and across the workspace, then makes one that sets a priority and
        the smoke test's label, changes its priority (the label stays), and deletes it. Changing templates is for
        project admins, so those steps skip for anyone else."""

        async def template(action, **arguments):
            return await self.project("template", action, kind="workitem", **arguments)

        await self.check("template list for the project", lambda: template("list"))
        await self.check("template list for the workspace", lambda: self.call("template", "list", kind="workitem"))

        data = {"name": "Smoke: ", "priority": "low", "labels": [label["id"]] if label else []}
        created = await self.check(
            "template create", lambda: template("create", name=self.tag, template_data=json.dumps(data))
        )
        if not created:
            return
        template_id = created["id"]
        cleanup = ("template delete", lambda: template("delete", template_id=template_id))
        self.cleanup.append(cleanup)

        async def listed():
            found = [row["id"] for row in rows(await template("list"))]
            if template_id not in found:
                raise Failed(f"the new template isn't in the project's {len(found)}")

        async def merged():
            changed = await template("update", template_id=template_id, template_data=json.dumps({"priority": "high"}))
            kept = [row["id"] for row in changed["template_data"]["labels"]]
            if changed["template_data"]["priority"] != "high" or kept != data["labels"]:
                raise Failed(f"expected priority high and the label kept, got {changed['template_data']}")

        await self.check("template list finds it", listed)

        async def deleted():
            await template("delete", template_id=template_id)
            self.cleanup.remove(cleanup)

        await self.check("template update merges template_data", merged)
        await self.check("template delete", deleted)

    async def pages(self, work_item_id):
        page = await self.check(
            "page create",
            lambda: self.project("page", "create", name=self.tag, description_html="<p>Smoke test page</p>"),
        )
        if not page:
            return

        async def delete_page():
            await self.project("page", "archive", page_id=page["id"])
            await self.project("page", "delete", page_id=page["id"])

        self.cleanup.append(("page archive and delete", delete_page))
        await self.check("page retrieve", lambda: self.project("page", "retrieve", page_id=page["id"]))
        await self.check(
            "page update",
            lambda: self.project(
                "page", "update", page_id=page["id"], description_html="<p>Updated by the smoke test</p>"
            ),
        )
        page_link = await self.check(
            "page attach_to_workitem",
            lambda: self.project("page", "attach_to_workitem", workitem_id=work_item_id, page_id=page["id"]),
        )
        await self.check(
            "page list_workitem_pages", lambda: self.project("page", "list_workitem_pages", workitem_id=work_item_id)
        )
        if page_link:
            await self.check(
                "page detach_from_workitem",
                lambda: self.project(
                    "page", "detach_from_workitem", workitem_id=work_item_id, workitem_page_id=page_link["id"]
                ),
            )

    async def relations(self, work_item_id, identifier):
        other = await self.check(
            "workitem create a second one", lambda: self.project("workitem", "create", name=f"{self.tag} (related)")
        )
        if not other:
            return
        other_id = other["id"]
        self.cleanup.append(
            ("workitem delete the second", lambda: self.project("workitem", "delete", workitem_id=other_id))
        )

        async def relation(action, **arguments):
            return await self.project("workitem_relation", action, workitem_id=work_item_id, **arguments)

        async def listed(kind, key):
            listing = await relation("list")
            found = [row["id"] for row in listing[kind][key]]
            if found != [other_id]:
                raise Failed(f"expected the second work item under {kind} {key!r}, got {len(found)}")

        async def blocked_by_pql():
            found = rows(await self.project("workitem", "list", pql=f'blockedBy("{identifier}")'))
            if [row["id"] for row in found] != [other_id]:
                raise Failed(f"expected the second work item to be blocked by {identifier}, got {len(found)}")

        dependency = await self.check(
            "workitem_relation create a dependency",
            lambda: relation("create", workitem_ids=[other_id], relation_type="blocking"),
        )
        if dependency:
            await self.check("workitem_relation list it", lambda: listed("dependencies", "blocking"))
            await self.check("workitem list finds it with blockedBy()", blocked_by_pql)
            await self.check(
                "workitem_relation delete it",
                lambda: relation("delete", related_workitem_id=other_id, is_dependency=True),
            )

        definitions = await self.check(
            "workitem_relation list_definitions", lambda: self.call("workitem_relation", "list_definitions")
        )
        relates_to = next(
            (row for row in (definitions or {}).get("custom_definitions", []) if row["outward"] == "relates to"), None
        )
        if relates_to is None:
            return
        custom = await self.check(
            "workitem_relation create a relates to",
            lambda: relation(
                "create",
                workitem_ids=[other_id],
                relation_definition_id=relates_to["id"],
                relation_definition_label="relates to",
            ),
        )
        if custom:
            await self.check("workitem_relation list it", lambda: listed("custom", "relates to"))
            await self.check("workitem_relation delete it", lambda: relation("delete", related_workitem_id=other_id))

    async def intake_triage(self):
        submitted = await self.check(
            "intake create", lambda: self.project("intake", "create", name=f"{self.tag} (intake request)")
        )
        if not submitted:
            return
        work_item_id = submitted["issue"]
        decided = {}

        async def remove():
            # Deleting a pending intake item deletes its work item too; an accepted one is an ordinary work item.
            if decided.get("status") == 1:
                await self.project("workitem", "delete", workitem_id=work_item_id)
            else:
                await self.project("intake", "delete", workitem_id=work_item_id)

        self.cleanup.append(("intake request delete", remove))

        async def accept():
            decided.update(await self.project("intake", "update", workitem_id=work_item_id, status=1))
            if decided.get("status") != 1:
                raise Failed(f"expected status 1 (accepted), got {decided.get('status')}")
            stored = await self.project("intake", "retrieve", workitem_id=work_item_id)
            if stored.get("status") != 1:
                raise Failed(f"retrieve shows status {stored.get('status')}, not 1 (accepted)")

        await self.check("intake update accepts it", accept)

    async def cycles_and_modules(self, work_item_id, identifier, me):
        async def filtered(tool, **ids):
            await self.finds_only(tool, "list_workitems", work_item_id, identifier, **ids)

        today = date.today()
        cycle = await self.check(
            "cycle create",
            lambda: self.project(
                "cycle",
                "create",
                name=self.tag,
                owned_by=me["id"],
                start_date=today.isoformat(),
                end_date=(today + timedelta(days=7)).isoformat(),
            ),
        )
        if cycle:
            self.cleanup.append(("cycle delete", lambda: self.project("cycle", "delete", cycle_id=cycle["id"])))
            await self.check(
                "cycle manage_workitems",
                lambda: self.project("cycle", "manage_workitems", cycle_id=cycle["id"], add_ids=work_item_id),
            )
            await self.check(
                "cycle list_workitems", lambda: self.project("cycle", "list_workitems", cycle_id=cycle["id"])
            )
            await self.check("cycle list_workitems with pql", lambda: filtered("cycle", cycle_id=cycle["id"]))

        module = await self.check("module create", lambda: self.project("module", "create", name=self.tag))
        if module:
            self.cleanup.append(("module delete", lambda: self.project("module", "delete", module_id=module["id"])))
            await self.check(
                "module manage_workitems",
                lambda: self.project("module", "manage_workitems", module_id=module["id"], add_ids=work_item_id),
            )
            await self.check(
                "module list_workitems", lambda: self.project("module", "list_workitems", module_id=module["id"])
            )
            await self.check("module list_workitems with pql", lambda: filtered("module", module_id=module["id"]))

    async def archive(self, work_item_id, identifier, states):
        completed = next((state for state in states if state.get("group") == "completed"), None)
        if completed is None:
            print("skip  workitem archive: the project has no completed state")
            return

        async def complete_and_archive():
            await self.project("workitem", "update", workitem_id=work_item_id, state=completed["id"])
            await self.project("workitem", "archive", workitem_id=work_item_id)
            return True

        if await self.check("workitem archive", complete_and_archive):
            await self.check(
                "workitem list_archived finds it by pql",
                lambda: self.finds_only("workitem", "list_archived", work_item_id, identifier),
            )
            await self.check(
                "workitem unarchive",
                lambda: self.project("workitem", "archive", workitem_id=work_item_id, archive=False),
            )

    async def clean_up(self):
        for name, step in reversed(self.cleanup):
            await self.check(f"clean up: {name}", step)


def connect():
    """A client for the in-process server, or for the shared server at SMOKE_MCP_URL."""
    url = os.getenv("SMOKE_MCP_URL", "").strip()
    if not url:
        return Client(build_server())
    return Client(StreamableHttpTransport(url, headers={"Authorization": f"Bearer {os.environ['PLANE_API_KEY']}"}))


async def oauth_discovery(run, url):
    """The documents OAuth clients such as claude.ai read to find the sign-in, when the shared server has OAuth on."""
    async with httpx.AsyncClient(timeout=15) as http:
        challenge = await http.post(url, json={})
        header = challenge.headers.get("www-authenticate", "")
        if challenge.status_code != 401 or "resource_metadata=" not in header:
            print("skip  oauth discovery: the shared server has no OAuth set up (API keys only)")
            return

        async def protected_resource():
            metadata_url = header.split('resource_metadata="', 1)[1].split('"', 1)[0]
            metadata = (await http.get(metadata_url)).raise_for_status().json()
            if metadata.get("resource", "").rstrip("/") != url.rstrip("/"):
                raise Failed(f"resource is {metadata.get('resource')}, not {url}")
            return metadata["authorization_servers"][0]

        issuer = await run.check("oauth: protected resource document", protected_resource)
        if not issuer:
            return

        async def authorization_server():
            parts = urlsplit(issuer)
            # RFC 8414: the issuer's path goes after the well-known part.
            metadata_url = (
                f"{parts.scheme}://{parts.netloc}/.well-known/oauth-authorization-server{parts.path.rstrip('/')}"
            )
            metadata = (await http.get(metadata_url)).raise_for_status().json()
            for field in ("authorization_endpoint", "token_endpoint", "registration_endpoint"):
                if not metadata.get(field):
                    raise Failed(f"the authorization server document has no {field}")
            if "S256" not in metadata.get("code_challenge_methods_supported", []):
                raise Failed("the authorization server doesn't offer PKCE S256")

        await run.check("oauth: authorization server document", authorization_server)


async def smoke(project_id):
    async with connect() as client:
        run = Smoke(client, project_id)
        try:
            url = os.getenv("SMOKE_MCP_URL", "").strip()
            if url:
                await oauth_discovery(run, url)
            await run.run()
        finally:
            await run.clean_up()
    print(f"\n{run.passed} passed, {run.failed} failed")
    return run.failed == 0


def main():
    check_settings()
    project_id = os.getenv("SMOKE_PROJECT_ID")
    if not project_id:
        sys.exit("Set SMOKE_PROJECT_ID to a project the smoke test may write to.")
    sys.exit(0 if asyncio.run(smoke(project_id)) else 1)


if __name__ == "__main__":
    main()
