/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: work logs (time tracking). See TYPEB_CHANGES.md.

import useSWR from "swr";
import { WorkLogService } from "@plane/services";
import type { TWorkLogDayRange, TWorkLogExport } from "@plane/services";

export const workLogService = new WorkLogService();

/** Longest single entry the API takes: a week. */
export const WORK_LOG_MAX_MINUTES = 7 * 24 * 60;

const PENDING_EXPORT = new Set<TWorkLogExport["status"]>(["queued", "processing"]);

/** A work item's logs, newest day first. Pass enabled=false where the project has time tracking off. */
export function useWorkLogs(workspaceSlug: string, projectId: string, workItemId: string, enabled: boolean) {
  return useSWR(
    enabled ? ["typeb-work-logs", workspaceSlug, projectId, workItemId] : null,
    () => workLogService.list(workspaceSlug, projectId, workItemId),
    { revalidateOnFocus: false }
  );
}

export function useWorkLogSummary(workspaceSlug: string, projectId: string, range: TWorkLogDayRange, enabled: boolean) {
  return useSWR(
    enabled ? ["typeb-work-log-summary", workspaceSlug, projectId, range.logged_at__gte, range.logged_at__lte] : null,
    () => workLogService.summary(workspaceSlug, projectId, range),
    { revalidateOnFocus: false, keepPreviousData: true }
  );
}

/** The person's recent timesheet exports, checked every few seconds while one is being prepared. */
export function useWorkLogExports(workspaceSlug: string, enabled: boolean) {
  return useSWR(
    enabled ? ["typeb-work-log-exports", workspaceSlug] : null,
    () => workLogService.listExports(workspaceSlug),
    {
      revalidateOnFocus: false,
      refreshInterval: (exports) => (exports?.some((item) => PENDING_EXPORT.has(item.status)) ? 3000 : 0),
    }
  );
}

/** The message in an API error body: {error} for refusals, {field: [messages]} for invalid input. */
export function workLogErrorMessage(error: unknown): string | undefined {
  if (!error || typeof error !== "object") return undefined;
  const body = error as Record<string, unknown>;
  if (typeof body.error === "string") return body.error;
  for (const value of Object.values(body)) {
    if (Array.isArray(value) && typeof value[0] === "string") return value[0];
    if (typeof value === "string") return value;
  }
  return undefined;
}
