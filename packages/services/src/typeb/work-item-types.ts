/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TWorkItemType } from "./work-item-type.service";

/** The types of one project, in the order the API gives them: by level, then by name. */
export function projectWorkItemTypes(types: TWorkItemType[], projectId: string): TWorkItemType[] {
  return types.filter((type) => type.project_ids.includes(projectId));
}

/** The project's default type, if it has types on. */
export function defaultWorkItemType(types: TWorkItemType[], projectId: string): TWorkItemType | undefined {
  return projectWorkItemTypes(types, projectId).find((type) => type.is_default && !type.is_epic);
}

/**
 * The types a work item of the project can be given: active ones, epics left out. A work item keeps a type that was
 * deactivated after it was given, so its current type stays in the list.
 */
export function selectableWorkItemTypes(
  types: TWorkItemType[],
  projectId: string,
  currentTypeId?: string | null
): TWorkItemType[] {
  return projectWorkItemTypes(types, projectId).filter(
    (type) => !type.is_epic && (type.is_active || type.id === currentTypeId)
  );
}

/** The message in an API error body: {error} for refusals, {field: [messages]} for invalid input. */
export function workItemTypeErrorMessage(error: unknown): string | undefined {
  if (!error || typeof error !== "object") return undefined;
  const body = error as Record<string, unknown>;
  if (typeof body.error === "string") return body.error;
  for (const value of Object.values(body)) {
    if (Array.isArray(value) && typeof value[0] === "string") return value[0];
    if (typeof value === "string") return value;
  }
  return undefined;
}
