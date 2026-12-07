/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { API_BASE_URL } from "@plane/constants";

// Type B (see TYPEB_CHANGES.md): the list of a person's connected apps is served by the API (/auth/o/connections/).
// Plane's sign-in can only return to a page of this app, so it sends people here, and this leaves the app for it.
export const clientLoader = () => {
  window.location.replace(`${API_BASE_URL}/auth/o/connections/`);
  return null;
};

export default function OAuthConnections() {
  return null;
}
