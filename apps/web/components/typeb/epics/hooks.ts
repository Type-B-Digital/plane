/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: epics (see TYPEB_CHANGES.md). An epic is a work item whose type is the project's epic type.

import type { TWorkItemType } from "@plane/services";
// local imports
import { useWorkItemTypes } from "../work-item-types/hooks";
import { workItemTypeStore } from "../work-item-types/store";

/** The project's epic type (active or not), if it has one. Read it inside an observer. */
export function getEpicType(projectId: string | null | undefined): TWorkItemType | undefined {
  return workItemTypeStore.getProjectTypes(projectId).find((type) => type.is_epic);
}

/** Whether the project has epics on: an active epic type. */
export function areEpicsEnabled(projectId: string | null | undefined): boolean {
  return Boolean(getEpicType(projectId)?.is_active);
}

/** Whether the work item type is an epic type. */
export function isEpicType(typeId: string | null | undefined): boolean {
  return Boolean(workItemTypeStore.getTypeById(typeId)?.is_epic);
}

/** The project's epic type, with the workspace's types loaded. */
export function useEpicType(projectId: string | null | undefined, workspaceSlug?: string) {
  useWorkItemTypes(workspaceSlug);
  return getEpicType(projectId);
}
