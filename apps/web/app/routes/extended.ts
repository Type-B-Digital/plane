/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { layout, route } from "@react-router/dev/routes";
import type { RouteConfigEntry } from "@react-router/dev/routes";

export const extendedRoutes: RouteConfigEntry[] = [
  // Type B: back to the API's OAuth pages after signing in (see TYPEB_CHANGES.md). Exact paths, so a workspace
  // whose slug is "oauth" keeps its own pages.
  route("oauth/continue", "routes/typeb/oauth-continue.tsx"),
  route("oauth/connections", "routes/typeb/oauth-connections.tsx"),
  // Type B: project settings > Time tracking, > Templates and > Work item types (see TYPEB_CHANGES.md). mergeRoutes
  // merges layouts by file, so these repeat core.ts's layout files to put the pages inside the project settings layout.
  layout("./(all)/layout.tsx", [
    layout("./(all)/[workspaceSlug]/layout.tsx", [
      layout("./(all)/[workspaceSlug]/(settings)/layout.tsx", [
        layout("./(all)/[workspaceSlug]/(settings)/settings/projects/layout.tsx", [
          layout("./(all)/[workspaceSlug]/(settings)/settings/projects/[projectId]/layout.tsx", [
            route(
              ":workspaceSlug/settings/projects/:projectId/features/time-tracking",
              "routes/typeb/project-time-tracking.tsx"
            ),
            // Type B: project settings > Work item types (see TYPEB_CHANGES.md)
            route(
              ":workspaceSlug/settings/projects/:projectId/work-item-types",
              "routes/typeb/project-work-item-types.tsx"
            ),
            // Type B: project settings > Templates (see TYPEB_CHANGES.md)
            route(
              ":workspaceSlug/settings/projects/:projectId/templates",
              "routes/typeb/project-work-item-templates.tsx"
            ),
          ]),
        ]),
      ]),
    ]),
  ]),
];
