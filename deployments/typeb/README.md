# Type B builds and deploys

How this fork's images are built, how servers run them, and how upstream releases come in.

- `preview` mirrors upstream `makeplane/plane`. We don't commit to it.
- `typeb/main` is our branch. Features reach it through pull requests, and upstream releases arrive as merge pull requests.
- Every push to `typeb/main` builds images and pushes them to GitHub Container Registry. Servers run those images, with Plane's Compose file plus the override in this folder.

## One-time GitHub setup

These need a repo admin.

1. **Create `typeb/main`** at the upstream release we build on, then merge our branches into it through pull requests:

   ```bash
   git push origin v1.5.1^{commit}:refs/heads/typeb/main
   ```

2. **Make `typeb/main` the default branch** (Settings → General). Scheduled workflows only run from the default branch, and **Run workflow** only lists workflows that are on it.
3. **Disable "Branch Build CE"** (Actions → Branch Build CE → ⋯ → Disable workflow). It pushes to makeplane's Docker Hub, so it fails on every `preview` sync. Disabling it in GitHub keeps the file unchanged for upstream merges.
4. **Add the `UPSTREAM_SYNC_TOKEN` secret** (Settings → Secrets and variables → Actions). Use a fine-grained token for this repo only, with read and write on **Contents**, **Pull requests** and **Workflows**. Upstream's history changes workflow files, and the default Actions token can't push those. Pull requests opened with this token also run the PR checks. Prefer a bot account's token, and note its expiry date.
5. **After the first build, set the images' visibility** (organization → Packages → each `plane-*` package → Package settings). Public images need no login on servers, and the source is public anyway. For private images, run `docker login ghcr.io` on each server with a token that has `read:packages`.

## Images and tags

`.github/workflows/typeb-images.yml` builds seven images under `ghcr.io/type-b-digital/`: `plane-frontend`, `plane-space`, `plane-admin`, `plane-live`, `plane-backend` and `plane-proxy`, the same images as makeplane's built from our code, and `plane-mcp`, the team's MCP server for Claude (`deployments/mcp/`). Only `linux/amd64` is built.

| Built from                                                           | Tags                                                                                  |
| -------------------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| A push to `typeb/main`                                               | `main`, `sha-<commit>`                                                                |
| A release tag such as `typeb-v1.5.1-1`                               | `v1.5.1-1`, `sha-<commit>`                                                            |
| Another branch, run by hand (Actions → Type B images → Run workflow) | the branch name with `/` as `-`, such as `feat-r2-presigned-put`, plus `sha-<commit>` |

A release version is the upstream version it's built on plus our build number, which starts again at 1 after each upstream merge. To cut one from the current `typeb/main`:

```bash
git fetch origin
git tag typeb-v1.5.1-1 origin/typeb/main
git push origin typeb-v1.5.1-1
```

## Run a server

A server keeps the CLI installer's layout, so an existing install can switch over in place:

```
plane-app/
  docker-compose.yaml        deployments/cli/community/docker-compose.yml, from the commit you deploy
  docker-compose.typeb.yml   deployments/typeb/docker-compose.typeb.yml, from the same commit
  plane.env                  your settings
```

`plane.env` starts as a copy of `deployments/cli/community/variables.env`. Set `TYPEB_RELEASE`, `SECRET_KEY`, the domain, and the R2 settings from `deployments/r2/README.md`. It holds secrets: keep the filled-in copy in the private secret store, never in this repo.

From inside `plane-app/`, so the Compose project stays `plane-app` and keeps using the existing volumes:

```bash
docker compose -f docker-compose.yaml -f docker-compose.typeb.yml --env-file plane.env pull
```

```bash
docker compose -f docker-compose.yaml -f docker-compose.typeb.yml --env-file plane.env up -d
```

- The migrator applies database migrations on `up` and then exits. If something looks wrong, check its output with `logs migrator`.
- The override keeps the bundled MinIO stopped. To copy files off it during the move to R2, add `--profile minio` to the command.
- Don't run the CLI installer's upgrade on these servers. It downloads makeplane's `docker-compose.yaml` over ours.

**Staging** runs `TYPEB_RELEASE=main` with its own database and R2 bucket. After each `typeb/main` build, run `pull` and `up -d` again. **Production** pins a release such as `v1.5.1-1`. To roll back, set the previous release and run the same two commands. Migrations don't roll back, so if the newer release added any, restore the database backup taken before the upgrade: run `sudo systemctl start typeb-plane-backup` before each upgrade.

### Backups

`backup/` backs up the database, every uploaded file and the config every night. It encrypts them with age and keeps them in a separate R2 bucket, in daily, weekly, monthly and yearly tiers whose retention the bucket enforces. Before uploading, each run proves its dump restores. Setup, retention and restores are in [backup/README.md](backup/README.md).

### Changing SECRET_KEY

Plane encrypts its stored secrets, such as the SMTP password and OAuth client secrets, with a key derived from `SECRET_KEY`. After changing the key, move them to it rather than retyping them. With the old key in the shell's `OLD_SECRET_KEY`:

```bash
docker compose -f docker-compose.yaml -f docker-compose.typeb.yml --env-file plane.env run --rm -e OLD_SECRET_KEY api python manage.py typeb_reencrypt_secrets
```

It never prints the values, `--dry-run` only reports, and running it again changes nothing. A secret that reads with neither key is left alone and reported, so it can be entered again in the admin app. Changing the key also signs everyone out. The 1.3 installer shipped a published default `SECRET_KEY`; an install still using it should change it.

### Pages in the API

Our v1 API reads and writes project pages at `/api/v1/workspaces/<slug>/projects/<project id>/pages/`, the paths Plane's MCP server and SDK use. It also links pages to work items at `.../work-items/<work item id>/pages/`. These links exist only in the API so far: the web app doesn't show them. Changing a page's content or title goes through the live server, so open editors receive the change instead of saving over it. That needs two settings:

- **`LIVE_SERVER_SECRET_KEY`** in `plane.env`: a random value of at least 32 characters, for example from `openssl rand -hex 32`. The API and live containers both read it. The installer's default, `change-this-key-on-deployment`, is refused.
- **`TYPEB_LIVE_URL`**: the live server's address inside the Compose network. The override sets it to `http://live:3000/live`; set it in `plane.env` only if the live server runs elsewhere.

Without them, reading pages and changing their other fields still works. So does changing the content of a page nobody has opened in the editor yet. Any other content or title change returns 503. The proxy answers the live server's write route (`/live/typeb/`) with 404, so only containers on the network can reach it.

### Work item filtering in the API

Work item lists take a `pql` parameter in Plane's query language, as the MCP server sends it: a project's list, a cycle's and a module's lists, the workspace-wide list at `.../work-items/`, the count at `.../work-items/count/` and the archived list at `.../projects/<project id>/archived-work-items/`. The API also archives and restores work items. None of this needs settings. Fields for features this edition doesn't have (milestones, teamspaces, custom properties) return 400 with a message saying so.

To connect Claude, see `deployments/mcp/README.md`. That guide also covers raising `API_KEY_RATE_LIMIT`, which Claude can hit at the default 60 requests a minute.

### The shared MCP server

The override runs `mcp`, the team's MCP server for Claude, and the proxy sends `<WEB_URL>/mcp` to it, along with the two `/.well-known/oauth-*` documents that tell Claude where to sign in. People connect with a Plane sign-in (OAuth) or their own API key; see `deployments/mcp/README.md`. It reaches the API inside the Compose network (`http://api:8000`) and keeps its OAuth state in Plane's Redis. Settings, in `plane.env`:

- **`MCP_WORKSPACE_SLUG`**: the workspace part of Plane's URLs. API key requests that don't name a workspace get this one, so people only configure their key. (With OAuth, people pick the workspace when they approve.)
- **`MCP_OAUTH_CLIENT_ID`** and **`MCP_OAUTH_CLIENT_SECRET`**: the MCP server's app in Plane, which turns on sign-in for claude.ai, Claude's mobile apps and Claude Desktop. Make it once, after the API has started, then restart `mcp`:

  ```bash
  docker compose -f docker-compose.yaml -f docker-compose.typeb.yml --env-file plane.env exec api \
    python manage.py typeb_oauth_app create --name Claude --redirect-uri <WEB_URL>/mcp/auth/callback
  ```

  It prints the client ID and secret once. Left empty, only API keys work.

- **`MCP_OAUTH_SIGNING_KEY`** (optional): signs the tokens the MCP server gives Claude, and encrypts the Plane tokens it keeps. Defaults to the client secret. Changing it, or the client secret, signs everyone out of Claude; they connect again.
- **`MCP_REDIS_URL`** (optional): where the OAuth state goes. Defaults to database 3 of Plane's own Redis, `redis://plane-redis:6379/3`.

`typeb_oauth_app list` shows the app and how many people are connected, `typeb_oauth_app revoke --email <address>` (or `--all`) ends connections, and `rotate-secret` and `disable` do what they say. People can see and disconnect their own at `<WEB_URL>/auth/o/connections/`.

It checks each request's key or token with the API, so each Claude request costs about twice as many API calls. Raise `API_KEY_RATE_LIMIT` as that guide says. The limit counts each OAuth connection like one API key.

## Upstream releases

`.github/workflows/typeb-upstream-watch.yml` runs every day at 05:23 UTC, and can also be run by hand. When `makeplane/plane` publishes a release that `typeb/main` doesn't include, it pushes the release to a branch named `upstream/<version>` and opens a pull request, `chore: merge upstream <version>`, into `typeb/main`. The pull request lists the merge checks.

- Merge it with **Create a merge commit**. Squashing or rebasing drops upstream's history, and the next merge then conflicts everywhere.
- Close it without merging to skip that release. The next release gets its own pull request.
- Without `UPSTREAM_SYNC_TOKEN`, a new release fails the run instead, and the run summary has the steps to start the merge by hand.

The upstream PR checks (lint, types, build, migrations, copyright headers, CodeQL) also run on pull requests into `typeb/main`. `TYPEB_CHANGES.md` lists the upstream files we changed to make that happen.
