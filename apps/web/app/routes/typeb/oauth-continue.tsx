/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { API_BASE_URL } from "@plane/constants";
import type { Route } from "./+types/oauth-continue";

// Type B (see TYPEB_CHANGES.md): the page where people let apps such as Claude use Plane as them is served by the API
// (/auth/o/authorize-app/). Plane's sign-in can only return to a page of this app, so it sends people here first,
// and this leaves the app for it with a full page load. The target is fixed; only the pending request's id is passed.
export const clientLoader = ({ request }: Route.ClientLoaderArgs) => {
  const requestId = new URL(request.url).searchParams.get("request") ?? "";
  window.location.replace(`${API_BASE_URL}/auth/o/authorize-app/?${new URLSearchParams({ request: requestId })}`);
  return null;
};

export default function OAuthContinue() {
  return null;
}
