# Type B changes

This is Type B's fork of [makeplane/plane](https://github.com/makeplane/plane), and Type B has modified it. This file lists every upstream file we change, so upstream merges know where to look. It also serves as the AGPL notice that the work was modified.

New code of our own lives in its own files and folders and isn't listed file by file: the `plane.typeb` Django app in `apps/api/plane/typeb/`, `apps/live/src/typeb/` and its tests in `apps/live/tests/typeb/`, `apps/web/app/routes/typeb/`, `apps/web/components/typeb/`, `deployments/mcp/`, `deployments/r2/`, `deployments/typeb/`, `.github/typeb/`, and the `.github/workflows/typeb-*.yml` workflows.

| Upstream file                                            | What we changed                                                                                                              | Since      |
| -------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- | ---------- |
| `apps/api/plane/bgtasks/issue_activities_task.py`        | Clearing an estimate is recorded in the activity; upstream raised naming the field from the new point, which is null         | 2026-12-08 |
| `apps/api/plane/app/views/issue/base.py`                 | Bulk delete records each deletion in the activity and drops recent visits, as deleting one work item does                    | 2026-12-08 |
| `apps/web/hooks/use-bulk-operation-status.ts`            | Turns bulk operations on: re-exports our hook, which allows them wherever work items can be edited                           | 2026-12-08 |
| `apps/web/components/gantt-chart/chart/main-content.tsx` | Selection is on only where the timeline lets blocks be selected (work items, not modules)                                    | 2026-12-08 |
| `apps/web/components/issues/bulk-operations/root.tsx`    | Shows our bulk-edit toolbar in place of the upgrade banner                                                                   | 2026-12-08 |
| `packages/i18n/src/locales/*/work-item.json`             | Strings for the bulk-edit toolbar, under `bulk_operations`                                                                   | 2026-12-08 |
| `apps/api/plane/api/views/base.py`                       | v1 views accept OAuth access tokens (`Authorization: Bearer plane_oauth_at_...`) next to API keys                            | 2026-12-08 |
| `apps/api/plane/api/rate_limit.py`                       | An OAuth access token counts against its connection's rate limit, as an API key does                                         | 2026-12-08 |
| `apps/web/app/routes/extended.ts`                        | Adds `/oauth/continue` and `/oauth/connections`, which return to the API's OAuth pages after sign-in                         | 2026-12-08 |
| `apps/web/caddy/Caddyfile`                               | No per-client rate limit on the app's files: a page load needs ~350, upstream allowed 300 a minute                           | 2026-12-04 |
| `apps/admin/caddy/Caddyfile`                             | No per-client rate limit on the admin app's files, as in `apps/web/caddy/Caddyfile`                                          | 2026-12-04 |
| `apps/api/migrations_lockfile.txt`                       | Has a `typeb:` line for our app's migrations. `makemigrations` writes it; don't edit it by hand                              | 2026-12-04 |
| `apps/api/plane/bgtasks/page_version_task.py`            | Reads `description_json`, so page versions get saved; upstream's open fix for makeplane/plane#10150                          | 2026-12-03 |
| `apps/api/plane/urls.py`                                 | Mounts our v1 routes (`overrides` before Plane's own, so they win; `urls` after), v2 and web-app routes, OAuth at `/auth/o/` | 2026-12-03 |
| `apps/live/src/services/page/handler.ts`                 | A document opened for an API page write loads from the content the API sent                                                  | 2026-12-03 |
| `apps/live/src/controllers/index.ts`                     | Registers our page-write route                                                                                               | 2026-12-03 |
| `apps/proxy/Caddyfile.ce`                                | Answers `/live/typeb/*` with 404, so only the network reaches it; routes `/mcp` and `/.well-known/oauth-*` to our MCP server | 2026-12-03 |
| `apps/api/plane/settings/common.py`                      | Adds our `plane.typeb` app to `INSTALLED_APPS`                                                                               | 2026-12-02 |
| `apps/api/plane/settings/storage.py`                     | `AWS_S3_UPLOAD_METHOD=PUT` makes `generate_presigned_post` return a presigned PUT, for Cloudflare R2                         | 2026-12-01 |
| `apps/api/plane/tests/unit/settings/test_storage.py`     | Tests for the PUT mode                                                                                                       | 2026-12-01 |
| `packages/types/src/file.ts`                             | `upload_data` can be a presigned PUT; adds `TFileUploadPayload`                                                              | 2026-12-01 |
| `packages/services/src/file/helper.ts`                   | `generateFileUploadPayload` returns the file and signed headers for a PUT                                                    | 2026-12-01 |
| `packages/services/src/file/helper.test.ts`              | Tests for the POST and PUT payloads                                                                                          | 2026-12-01 |
| `packages/services/src/file/file-upload.service.ts`      | Sends PUT uploads                                                                                                            | 2026-12-01 |
| `apps/web/services/file-upload.service.ts`               | Sends PUT uploads                                                                                                            | 2026-12-01 |
| `apps/api/.env.example`                                  | Documents `AWS_S3_UPLOAD_METHOD`                                                                                             | 2026-12-01 |
| `deployments/cli/community/variables.env`                | Adds `AWS_S3_UPLOAD_METHOD`                                                                                                  | 2026-12-01 |
| `deployments/cli/community/docker-compose.yml`           | Passes `AWS_S3_UPLOAD_METHOD` to the API containers                                                                          | 2026-12-01 |
| `.github/workflows/codeql.yml`                           | Also runs on pushes and pull requests to `typeb/main`                                                                        | 2026-12-01 |
| `.github/workflows/copyright-check.yml`                  | Also runs on pull requests into `typeb/main`                                                                                 | 2026-12-01 |
| `.github/workflows/i18n-sync-check.yml`                  | Also runs on pull requests into `typeb/main`                                                                                 | 2026-12-01 |
| `.github/workflows/migration-check.yml`                  | Also runs on pull requests into `typeb/main`                                                                                 | 2026-12-01 |
| `.github/workflows/pull-request-build-lint-api.yml`      | Also runs on pull requests into `typeb/main`                                                                                 | 2026-12-01 |
| `.github/workflows/pull-request-build-lint-web-apps.yml` | Also runs on pull requests into `typeb/main`                                                                                 | 2026-12-01 |
