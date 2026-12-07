/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { route } from "@react-router/dev/routes";
import type { RouteConfigEntry } from "@react-router/dev/routes";

export const extendedRoutes: RouteConfigEntry[] = [
  // Type B: back to the API's OAuth pages after signing in (see TYPEB_CHANGES.md). Exact paths, so a workspace
  // whose slug is "oauth" keeps its own pages.
  route("oauth/continue", "routes/typeb/oauth-continue.tsx"),
  route("oauth/connections", "routes/typeb/oauth-connections.tsx"),
];
