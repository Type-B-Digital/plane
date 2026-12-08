/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: fix for the work item layouts (see TYPEB_CHANGES.md).

import type { MouseEvent } from "react";

/**
 * Click handler for the wrapper around a work item's quick actions in the list, kanban and calendar layouts.
 *
 * The wrapper sits inside the row's link, so its own clicks must neither reach the link's handler (which opens
 * the peek view) nor follow the link. The edit and copy modals opened from the menu are portalled, but React
 * still bubbles their clicks through this wrapper: preventing their default as well cancelled the modal form's
 * submit, so its Update button did nothing. Only clicks on the wrapper's own elements have their default
 * prevented.
 */
export const handleQuickActionsWrapperClick = (e: MouseEvent<HTMLElement>) => {
  e.stopPropagation();
  if (e.target instanceof Node && e.currentTarget.contains(e.target)) e.preventDefault();
};
