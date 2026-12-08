/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TIssue } from "@plane/types";

/**
 * The selected work items' ids grouped by project, in the order they were selected. The API takes one project per
 * request, so a selection across projects (a workspace view, a profile) becomes one request per project. Ids that
 * aren't work items in the store are left out.
 */
export const groupWorkItemsByProject = (
  selectedIds: string[],
  getWorkItem: (id: string) => Pick<TIssue, "id" | "project_id"> | undefined
): Record<string, string[]> => {
  const groups: Record<string, string[]> = {};
  for (const id of selectedIds) {
    const projectId = getWorkItem(id)?.project_id;
    if (!projectId) continue;
    (groups[projectId] ??= []).push(id);
  }
  return groups;
};

/** The API's error codes the web app already has a translated message for, under `bulk_operations.error_details`. */
const ERROR_DETAILS: Record<number, string> = {
  4091: "invalid_archive_state_group",
  4100: "invalid_issue_start_date",
  4101: "invalid_issue_start_date",
  4102: "invalid_issue_target_date",
};

const asRecord = (error: unknown): Record<string, unknown> | undefined =>
  error && typeof error === "object" ? (error as Record<string, unknown>) : undefined;

/** The `bulk_operations.error_details` key for a failed request, when the web app has a message for its error code. */
export const getErrorDetailsKey = (error: unknown): string | undefined => {
  const code = asRecord(error)?.error_code;
  return typeof code === "number" ? ERROR_DETAILS[code] : undefined;
};

/** The API's own explanation of a refused request, such as a guest editing work items they didn't create. */
export const getErrorMessage = (error: unknown): string | undefined => {
  const message = asRecord(error)?.error;
  return typeof message === "string" && message.length > 0 ? message : undefined;
};
