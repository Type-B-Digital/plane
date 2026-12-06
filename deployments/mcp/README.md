# Claude in Plane (MCP)

Claude reads and changes our Plane through Plane's official MCP server, [`plane-mcp-server`](https://github.com/makeplane/plane-mcp-server) 0.3.7. This folder runs that server unchanged except for two things:

- It hides the tools for paid-edition features our Plane doesn't have, so Claude never tries them.
- It replaces the server's instructions with notes on what works here.

Everyone uses their own API key, so Claude acts as them, with their permissions. There are two ways to connect:

| Claude app                                        | How it connects                                                                                       |
| ------------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| Claude Code (terminal, IDE, the desktop Code tab) | The team's shared server at `<your Plane URL>/mcp`. Nothing to install.                               |
| Claude Desktop's chat                             | The same server, run on your own machine with uv.                                                     |
| claude.ai in a browser, and the mobile apps       | Not yet. They connect to remote servers only through OAuth sign-in, which our edition of Plane lacks. |

## Set up

1. **Create an API key** in Plane: profile settings → **API tokens** (`<your Plane URL>/settings/profile/api-tokens/`). Treat it like a password. Anyone holding it can act as you in Plane.
2. **Add the server to Claude.**

   **Claude Code**, in a terminal:

   ```bash
   claude mcp add --transport http --scope user plane <your Plane URL>/mcp --header "Authorization: Bearer <your API key>"
   ```

   The shared server checks your key with Plane on every request and never stores it.

   **Claude Desktop's chat** runs the server locally. First **install uv**, which fetches and runs it: `brew install uv`, or see [uv's install guide](https://docs.astral.sh/uv/getting-started/installation/). You need three values:
   - **`PLANE_BASE_URL`:** our Plane's address, without `/api`.
   - **`PLANE_WORKSPACE_SLUG`:** the workspace part of Plane's URLs, as in `<your Plane URL>/<slug>/projects/`.
   - **`PLANE_API_KEY`:** your key.

   Then open Settings → Developer → Edit Config, add this to `claude_desktop_config.json`, and restart Claude:

   ```json
   {
     "mcpServers": {
       "plane": {
         "command": "uvx",
         "args": [
           "--from",
           "git+https://github.com/Type-B-Digital/plane@typeb/main#subdirectory=deployments/mcp",
           "typeb-plane-mcp"
         ],
         "env": {
           "PLANE_BASE_URL": "<your Plane URL>",
           "PLANE_WORKSPACE_SLUG": "<workspace slug>",
           "PLANE_API_KEY": "<your API key>"
         }
       }
     }
   }
   ```

   If Claude Desktop says it can't find `uvx`, replace `"uvx"` with the full path that `which uvx` prints.

   Claude Code can run it locally the same way, for example against a Plane that doesn't run the shared server yet:

   ```bash
   claude mcp add plane --scope user -e PLANE_BASE_URL=<your Plane URL> -e PLANE_WORKSPACE_SLUG=<workspace slug> -e PLANE_API_KEY=<your API key> -- uvx --from "git+https://github.com/Type-B-Digital/plane@typeb/main#subdirectory=deployments/mcp" typeb-plane-mcp
   ```

3. **Try it:** ask Claude "What are my open work items in Plane?". Locally, the first start takes a minute while uv downloads the server.

Locally, `PLANE_BASE_URL` is required. Without it, the server would send your key to Plane's cloud. uv keeps the version it first downloaded. To pick up later changes to this folder, run `uv cache clean` and restart Claude. The shared server updates with Plane.

## What Claude can do

| Tool                                                                            | Notes                                                                                                                                                                                                                                               |
| ------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `workitem`                                                                      | Everything, including PQL filters on lists and counts across the workspace (for example `priority = "urgent" AND assignee = currentUser()`), archiving, labels and assignees. No work item types or epics; this edition doesn't have them.          |
| `cycle`, `module`                                                               | Everything, including PQL on their work item lists.                                                                                                                                                                                                 |
| `workitem_relation`                                                             | Dependencies (blocking, start and finish before or after) and the built-in relations: relates to, duplicate of, implements. No custom relation types. Two work items can have only one relation, so Claude removes the old one to change it.        |
| `view`                                                                          | Read-only: lists the views people made in the app, with each view's filters as PQL, so Claude can fetch its work items ("what's in my Sprint bugs view?"). Views are made and changed in the app.                                                   |
| `page`                                                                          | Project pages: read, create, edit, archive, delete, and link to work items. No workspace pages or collections.                                                                                                                                      |
| `workitem_comment`, `workitem_link`, `workitem_activity`, `workitem_attachment` | Everything.                                                                                                                                                                                                                                         |
| `project`, `state`, `label`, `intake`, `member`                                 | Mostly. Not available: project feature settings and work log summaries, workspace-level states, and changing members or roles (Claude can list members and roles). Only project and workspace admins can accept, decline or snooze intake requests. |
| `get_pql_reference`                                                             | The query language reference Claude reads before filtering.                                                                                                                                                                                         |

Hidden because this edition doesn't have them:

- customers and customer requests;
- initiatives, milestones and releases;
- dashboards;
- templates, work logs, work item types and custom properties;
- page collections, workspace settings and estimates;
- subscribers.

Claude can also find related work items with PQL, for example `blockedBy("WEB-5")`.

### Page edits

Claude's page edits show up straight away for anyone with the page open. An edit replaces the whole page with Claude's version, though, so anything typed between Claude reading the page and saving its edit is lost. Claude is told to re-read a page just before editing it, but don't ask it to edit a page someone is typing in.

## Rate limit

Plane allows each API key `API_KEY_RATE_LIMIT` requests a minute, 60 by default. Some Claude requests take several calls, and a long session can hit the limit, which shows up as "429 Too Many Requests". The shared server also checks the key with Plane on every request, so it uses about twice as many. To raise the limit, set `API_KEY_RATE_LIMIT=300/minute` in the server's `plane.env` (see `deployments/typeb/README.md`).

## The shared server

It runs as the `mcp` service in our Compose override, next to Plane, and Plane's proxy sends `/mcp` to it (see `deployments/typeb/README.md`). It's the same set-up served over HTTP by `typeb-plane-mcp-http`, in plane-mcp-server's header mode:

- Every request carries the caller's key as `Authorization: Bearer <key>`, and the server checks it against `/api/v1/users/me/` before doing anything. There's no other login.
- `MCP_WORKSPACE_SLUG` in `plane.env` is the workspace for requests that don't send an `x-workspace-slug` header, so clients only need their key.
- Tool calls' arguments and results stay out of its logs (`LOG_PAYLOADS=false`), and so do keys. One exception: when a query fails to parse, the official server logs that query.

## Check a deploy

`typeb-plane-mcp-smoke` runs about 75 checks through the MCP server, covering every tool action above that Claude uses day to day.

- **Reads** span the workspace.
- **Writes** happen in one project you choose. It creates a label, two work items, an intake request, a page, a cycle and a module named "MCP smoke test <time>", and deletes them again.
- **Which project:** use a scratch project with cycles, modules and intake switched on (project settings → Features), and an API key of one of its admins. With a member's key it skips the intake decision, which needs an admin.
- **Rate limit:** at the default limit, it waits a minute when it gets there.

Run it against staging after each deploy, and before changing the server version below:

```bash
PLANE_BASE_URL=<staging URL> PLANE_WORKSPACE_SLUG=<slug> PLANE_API_KEY=<key> SMOKE_PROJECT_ID=<project id> \
  uvx --from "git+https://github.com/Type-B-Digital/plane@typeb/main#subdirectory=deployments/mcp" typeb-plane-mcp-smoke
```

That runs the server in-process. To check the shared server instead, add `SMOKE_MCP_URL=<staging URL>/mcp`.

## Maintaining it

- `typeb_plane_mcp/server.py` holds the hidden tools and Claude's instructions.
- The server version is pinned in `pyproject.toml`. Before raising it:
  - check that the hidden tool names still exist;
  - run the smoke test against staging.
- The tool list was checked against our v1 API routes: each tool's SDK calls were resolved against the routes the API serves.
- When we add an API feature, take its tool out of `UNAVAILABLE_TOOLS` and add a check to `typeb_plane_mcp/smoke.py`.
- The server logs each tool call. Our wrapper leaves out arguments and results; set `LOG_PAYLOADS=true` in the server's environment to include them while debugging.
