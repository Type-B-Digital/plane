/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: work item templates. See TYPEB_CHANGES.md.

import useSWR from "swr";
import { WorkItemTemplateService } from "@plane/services";

export const workItemTemplateService = new WorkItemTemplateService();

/** The longest template name and work item title the API takes. */
export const TEMPLATE_NAME_MAX_LENGTH = 255;

export const workItemTemplatesKey = (workspaceSlug: string, projectId: string) =>
  ["typeb-work-item-templates", workspaceSlug, projectId] as const;

/** A project's templates, by name. Pass enabled=false where the person can't use templates (guests). */
export function useWorkItemTemplates(workspaceSlug: string, projectId: string | null | undefined, enabled: boolean) {
  return useSWR(
    enabled && workspaceSlug && projectId ? workItemTemplatesKey(workspaceSlug, projectId) : null,
    () => workItemTemplateService.list(workspaceSlug, projectId ?? ""),
    { revalidateOnFocus: false }
  );
}

/** The message in an API error body: {error} for refusals, {field: [messages]} for invalid input. */
export function templateErrorMessage(error: unknown): string | undefined {
  if (!error || typeof error !== "object") return undefined;
  const body = error as Record<string, unknown>;
  if (typeof body.error === "string") return body.error;
  for (const value of Object.values(body)) {
    if (Array.isArray(value) && typeof value[0] === "string") return value[0];
    if (typeof value === "string") return value;
  }
  return undefined;
}
