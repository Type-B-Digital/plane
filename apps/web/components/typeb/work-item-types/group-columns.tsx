/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: work item types (see TYPEB_CHANGES.md). Columns for grouping work items by type.

import { WorkItemsOutline } from "@makeplane/propel/icons";
import type { IGroupByColumn, TGetColumns } from "@plane/types";
// store
import { store } from "@/lib/store-context";
// local imports
import { workItemTypeStore } from "./store";
import { WorkItemTypeLogo } from "./type-icon";

/** One column per type of the project, epics left out. A deactivated type keeps its column (work items keep it), but
 * nothing can be moved into it or quick-added to it. Across projects, every type the user can see plus "None" for
 * work items of projects with types off. */
export const getWorkItemTypeColumns = ({ projectId: givenProjectId, isWorkspaceLevel }: TGetColumns) => {
  // Project layouts don't always pass their project; the URL names it.
  const projectId = isWorkspaceLevel ? undefined : (givenProjectId ?? store.router.projectId);
  const types = (
    projectId ? workItemTypeStore.getProjectTypes(projectId) : Object.values(workItemTypeStore.typeMap)
  ).filter((type) => !type.is_epic);
  const columns: IGroupByColumn[] = types.map((type) => ({
    id: type.id,
    name: type.name,
    icon: <WorkItemTypeLogo logo={type.logo_props} size={16} />,
    payload: { type_id: type.id },
    isDropDisabled: !type.is_active,
    dropErrorMessage: type.is_active ? undefined : workItemTypeStore.inactiveColumnMessage || undefined,
  }));
  if (!projectId) {
    columns.push({
      id: "None",
      name: "None",
      icon: <WorkItemsOutline className="size-4 text-tertiary" />,
      payload: {},
    });
  }
  return columns;
};

/** Whether a group of a layout grouped by type is a deactivated type's: no quick add there. */
export const isInactiveWorkItemTypeGroup = (groupBy: string | null | undefined, groupId: string | null | undefined) =>
  groupBy === "type_id" && workItemTypeStore.getTypeById(groupId)?.is_active === false;
