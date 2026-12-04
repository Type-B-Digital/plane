# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Checks the MCP server against a Plane instance, calling each tool action Claude relies on through the MCP layer.

It reads across the workspace and writes only in the project named by SMOKE_PROJECT_ID: a label, a work item, a page,
a cycle and a module, each named "MCP smoke test <time>", all deleted again at the end. Run it against staging after
each deploy, with an API key for a project member:

    PLANE_BASE_URL=... PLANE_API_KEY=... PLANE_WORKSPACE_SLUG=... SMOKE_PROJECT_ID=... typeb-plane-mcp-smoke

It prints one line per check and exits non-zero if any failed.
"""

import asyncio
import json
import os
import sys
import time
from datetime import date, timedelta

from fastmcp import Client

from typeb_plane_mcp.server import UNAVAILABLE_TOOLS, build_server, check_settings


class Failed(Exception):
    pass


# A feature switched off on the smoke test's project (Project settings > Features) is skipped, not failed.
FEATURE_OFF = "not enabled for this project"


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
            # Plane allows API_KEY_RATE_LIMIT requests a minute per key (60 by default); a run makes about 75.
            print("wait  rate limited, retrying in a minute")
            await asyncio.sleep(61)
            result = await self.client.call_tool(tool, arguments, raise_on_error=False)
            data = payload(result)
        if result.is_error or (isinstance(data, str) and data.startswith("Error")):
            raise Failed(str(data)[:300])
        return data

    async def check(self, name, step):
        try:
            value = await step()
        except Exception as e:
            if FEATURE_OFF in str(e):
                print(f"skip  {name}: the feature is switched off on this project")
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
        await self.check("project list", lambda: self.call("project", "list"))
        project = await self.check("project retrieve", lambda: self.project("project", "retrieve"))
        states = rows(await self.check("state list", lambda: self.project("state", "list")) or [])
        for action in ("label", "cycle", "module", "intake", "page"):
            await self.check(f"{action} list", lambda action=action: self.project(action, "list"))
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

        await self.pages(work_item_id)
        await self.cycles_and_modules(work_item_id, identifier, me)
        await self.archive(work_item_id, identifier, states)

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


async def smoke(project_id):
    async with Client(build_server()) as client:
        run = Smoke(client, project_id)
        try:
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
