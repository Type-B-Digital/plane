/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useParams } from "next/navigation";
import { EIssuesStoreType } from "@plane/types";
// hooks
import { useCycle } from "@/hooks/store/use-cycle";
import { useIssueStoreType } from "@/hooks/use-issue-layout-store";

/**
 * The layouts whose work items can be selected for bulk changes: a project's work items, cycles, modules and views.
 * The layouts draw selection checkboxes only inside a project, so workspace views and profiles stay as they are;
 * archived work items and drafts can't be edited, and the community edition serves no epics or teamspaces.
 */
export const BULK_OPERATION_STORE_TYPES = [
  EIssuesStoreType.PROJECT,
  EIssuesStoreType.CYCLE,
  EIssuesStoreType.MODULE,
  EIssuesStoreType.PROJECT_VIEW,
] as const;

export type TBulkOperationStoreType = (typeof BULK_OPERATION_STORE_TYPES)[number];

const isBulkOperationStoreType = (storeType: EIssuesStoreType): storeType is TBulkOperationStoreType =>
  (BULK_OPERATION_STORE_TYPES as readonly EIssuesStoreType[]).includes(storeType);

/**
 * Whether the current layout lets people select work items and change them together. Type B serves the bulk
 * endpoints (plane/typeb/app/bulk_operations.py), so this is on wherever the work items can be edited one at a time:
 * not in a completed cycle, whose work items are read-only.
 */
export const useBulkOperationStatus = (): boolean => {
  const storeType = useIssueStoreType();
  const { cycleId } = useParams();
  const { getCycleById } = useCycle();

  if (!isBulkOperationStoreType(storeType)) return false;
  if (storeType === EIssuesStoreType.CYCLE && cycleId) {
    const status = getCycleById(cycleId.toString())?.status?.toLowerCase();
    if (status === "completed") return false;
  }
  return true;
};
