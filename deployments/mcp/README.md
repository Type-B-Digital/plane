# Claude in Plane (MCP)

Claude reads and changes our Plane through Plane's official MCP server, [`plane-mcp-server`](https://github.com/makeplane/plane-mcp-server) 0.3.7. This folder runs that server unchanged except for two things:

- It hides the tools for paid-edition features our Plane doesn't have, so Claude never tries them.
- It replaces the server's instructions with notes on what works here.

The team shares one copy of it, running next to Plane at `<your Plane URL>/mcp`. Everyone connects as themselves, with their own permissions, in one of two ways:

| Claude app                                          | How it connects                                                            |
| --------------------------------------------------- | -------------------------------------------------------------------------- |
| claude.ai in a browser, Claude Desktop, mobile apps | A connector you sign in to with your Plane account. Nothing to install.    |
| Claude Code (terminal, IDE, the desktop Code tab)   | The same sign-in, or your Plane API key if you prefer. Nothing to install. |

## Set up

### claude.ai, Claude Desktop and the mobile apps

1. In Claude, open **Settings → Connectors**, choose **Add custom connector**, name it Plane, and enter `<your Plane URL>/mcp`. On a Team or Enterprise plan, an owner may need to add it for the organization first; then each person connects it themselves.
2. Choose **Connect**. A browser page opens:
   - The MCP server asks whether to allow the app (it names it, for example Claude, and where it'll send you back). Allow it.
   - Sign in to Plane if you aren't already.
   - Plane shows who you're signed in as. Pick the workspace and choose **Allow**.
3. **Try it:** ask Claude "What are my open work items in Plane?".

Connectors you add on claude.ai also show up in Claude Desktop and the mobile apps. Claude keeps you connected as long as you use it at least every 90 days; after that, it asks you to sign in again.

### Claude Code

Add the server, then sign in from Claude Code:

```bash
claude mcp add --transport http --scope user plane <your Plane URL>/mcp
```

In Claude Code, run `/mcp`, pick **plane** and choose **Authenticate**. The same pages as above open in your browser.

To use an API key instead (for scripts, or a machine without a browser), create one in Plane under profile settings → **API tokens** (`<your Plane URL>/settings/profile/api-tokens/`) and add it as a header. Treat the key like a password: anyone holding it can act as you in Plane.

```bash
claude mcp add --transport http --scope user plane <your Plane URL>/mcp --header "Authorization: Bearer <your API key>"
```

With a key, Claude works in our main workspace (`MCP_WORKSPACE_SLUG`); with a sign-in, in the one you picked.

### Disconnecting

Remove the connector in Claude, or disconnect it in Plane at `<your Plane URL>/auth/o/connections/`, which ends its access at once. An admin can end anyone's with `typeb_oauth_app revoke` (see `deployments/typeb/README.md`).

### Running it locally

For a Plane that doesn't run the shared server, Claude Code or Claude Desktop can run this server on your own machine with [uv](https://docs.astral.sh/uv/getting-started/installation/) and an API key:

```bash
claude mcp add plane --scope user -e PLANE_BASE_URL=<your Plane URL> -e PLANE_WORKSPACE_SLUG=<workspace slug> -e PLANE_API_KEY=<your API key> -- uvx --from "git+https://github.com/Type-B-Digital/plane@typeb/main#subdirectory=deployments/mcp" typeb-plane-mcp
```

`PLANE_BASE_URL` is our Plane's address, without `/api`; it's required, because without it the server would send your key to Plane's cloud. `PLANE_WORKSPACE_SLUG` is the workspace part of Plane's URLs, as in `<your Plane URL>/<slug>/projects/`. uv keeps the version it first downloaded; to pick up later changes to this folder, run `uv cache clean` and restart Claude. Don't use `uvx plane-mcp-server` itself: it would show Claude the tools our Plane can't serve, and its instructions describe features we don't have.

## What Claude can do

| Tool                                                                            | Notes                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| ------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `workitem`                                                                      | Everything, including PQL filters on lists and counts across the workspace (for example `priority = "urgent" AND assignee = currentUser()`), archiving, labels, assignees and work item types (`type_id`). Epics are work items of the project's "Epic" type: Claude follows the epic steps in its instructions (resolve the type, create, `parent` for work items, `isEpic()` and `childOf()` in PQL).                                          |
| `workitem_type`                                                                 | A project's work item types, in projects with types on: list and read for anyone in the project, create, change and delete for project admins. Types are per project, so there's no workspace catalogue to import from. A type work items still have can't be deleted, only deactivated.                                                                                                                                                         |
| `cycle`, `module`                                                               | Everything, including PQL on their work item lists.                                                                                                                                                                                                                                                                                                                                                                                              |
| `workitem_relation`                                                             | Dependencies (blocking, start and finish before or after) and the built-in relations: relates to, duplicate of, implements. No custom relation types. Two work items can have only one relation, so Claude removes the old one to change it.                                                                                                                                                                                                     |
| `view`                                                                          | Read-only: lists the views people made in the app, with each view's filters as PQL, so Claude can fetch its work items ("what's in my Sprint bugs view?"). Views are made and changed in the app.                                                                                                                                                                                                                                                |
| `page`                                                                          | Project pages: read, create, edit, archive, delete, and link to work items. No workspace pages or collections.                                                                                                                                                                                                                                                                                                                                   |
| `workitem_comment`, `workitem_link`, `workitem_activity`, `workitem_attachment` | Everything.                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `work_log`                                                                      | Logs, lists, changes and deletes time spent on work items, in minutes, in projects with time tracking on. A log is always your own and dated today. You change only your own logs; project admins change anyone's. Guests can't log time.                                                                                                                                                                                                        |
| `project`, `state`, `label`, `intake`, `member`                                 | Mostly. `project worklog_summary` gives each work item's total time logged, in minutes. `project get_features` shows a project's features; project admins can turn them on and off with `update_features` (work item types only on; epics on or off). Not available: workspace-level states, and changing members or roles (Claude can list members and roles). Only project and workspace admins can accept, decline or snooze intake requests. |
| `project_estimate`                                                              | A project's estimate system (points, categories or time) and its values. Any project member can read them, so Claude can set a work item's estimate; only project admins can change them. Time values are minutes.                                                                                                                                                                                                                               |
| `template`                                                                      | Work item templates in a project: list, create, change and delete. Members can list them; only project admins change them. Page and project templates aren't available. Claude makes a work item from a template by reading it first.                                                                                                                                                                                                            |
| `get_pql_reference`                                                             | The query language reference Claude reads before filtering.                                                                                                                                                                                                                                                                                                                                                                                      |

Hidden because this edition doesn't have them:

- customers and customer requests;
- initiatives, milestones and releases;
- dashboards;
- custom properties;
- page collections and workspace settings;
- subscribers.

Claude can also find related work items with PQL, for example `blockedBy("WEB-5")`.

### Page edits

Claude's page edits show up straight away for anyone with the page open. An edit replaces the whole page with Claude's version, though, so anything typed between Claude reading the page and saving its edit is lost. Claude is told to re-read a page just before editing it, but don't ask it to edit a page someone is typing in.

## Rate limit

Plane allows each API key, and each sign-in connection, `API_KEY_RATE_LIMIT` requests a minute, 60 by default. Some Claude requests take several calls, and a long session can hit the limit, which shows up as "429 Too Many Requests". The shared server also checks the key or token with Plane, at most once a minute or five for each, so it uses a few more. To raise the limit, set `API_KEY_RATE_LIMIT=300/minute` in the server's `plane.env` (see `deployments/typeb/README.md`).

## The shared server

It runs as the `mcp` service in our Compose override, next to Plane, and Plane's proxy sends `/mcp` and the `/.well-known/oauth-*` discovery documents to it (see `deployments/typeb/README.md`). It's the same set-up served over HTTP by `typeb-plane-mcp-http`, taking two kinds of sign-in at the same address:

- **OAuth.** plane-mcp-server's OAuth mode, in front of our Plane's own OAuth (`apps/api/plane/typeb/oauth/`, at Plane's paid-edition paths `/auth/o/...`). MCP clients register with the server themselves (dynamic client registration) and get tokens of the server's own; the server keeps the Plane tokens behind them, encrypted, in Redis, and refreshes them. Plane's tokens act as the person in the one workspace they approved, and Plane only accepts them there. The server's own app in Plane is made with `typeb_oauth_app create`; Plane has no self-service registration. Client redirect URIs are limited to known MCP clients (Claude's, local ports for Claude Code, and the official server's list).
- **API keys.** `Authorization: Bearer plane_api_...`, checked against `/api/v1/users/me/`, as before. `MCP_WORKSPACE_SLUG` is the workspace for requests that don't send an `x-workspace-slug` header, so clients only need their key.
- A key or token Plane accepted is remembered by its hash for a few minutes, and when Plane answers 429 for one it accepted before, the earlier answer stands. Every tool call still sends the key or token to Plane, so revoking one takes effect at once.
- Without `MCP_OAUTH_CLIENT_ID` and `MCP_OAUTH_CLIENT_SECRET`, only API keys work.
- Tool calls' arguments and results stay out of its logs (`LOG_PAYLOADS=false`), and so do keys and tokens. One exception: when a query fails to parse, the official server logs that query.

## Check a deploy

`typeb-plane-mcp-smoke` runs about 95 checks through the MCP server, covering every tool action above that Claude uses day to day.

- **Reads** span the workspace.
- **Writes** happen in one project you choose. It creates a label, five work items (one an epic), an intake request, a page, a cycle, a module, a work log and a work item type named "MCP smoke test <time>", and deletes them again.
- **Which project:** use a scratch project with cycles, modules, intake and time tracking switched on (project settings → Features) and work item types and epics on (project settings → Work item types), and an API key of one of its admins. With a member's key it skips the intake decision and making a work item type, which need an admin. With time tracking, work item types or epics off it skips their checks.
- **Rate limit:** at the default limit, it waits a minute when it gets there.

Run it against staging after each deploy, and before changing the server version below:

```bash
PLANE_BASE_URL=<staging URL> PLANE_WORKSPACE_SLUG=<slug> PLANE_API_KEY=<key> SMOKE_PROJECT_ID=<project id> \
  uvx --from "git+https://github.com/Type-B-Digital/plane@typeb/main#subdirectory=deployments/mcp" typeb-plane-mcp-smoke
```

That runs the server in-process. To check the shared server instead, add `SMOKE_MCP_URL=<staging URL>/mcp`; it then also checks the OAuth discovery documents. The sign-in itself needs a browser: try it from Claude Code (`/mcp`, then **Authenticate**) after each deploy that touches it.

## Maintaining it

- `typeb_plane_mcp/server.py` holds the hidden tools and Claude's instructions.
- The server version is pinned in `pyproject.toml`. Before raising it:
  - check that the hidden tool names still exist;
  - run the smoke test against staging.
- The tool list was checked against our v1 API routes: each tool's SDK calls were resolved against the routes the API serves.
- When we add an API feature, take its tool out of `UNAVAILABLE_TOOLS` and add a check to `typeb_plane_mcp/smoke.py`.
- The server logs each tool call. Our wrapper leaves out arguments and results; set `LOG_PAYLOADS=true` in the server's environment to include them while debugging.
