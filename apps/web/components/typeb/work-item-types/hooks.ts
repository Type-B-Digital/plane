/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: work item types (see TYPEB_CHANGES.md).

import { useEffect } from "react";
import { useParams } from "next/navigation";
// hooks
import { useProject } from "@/hooks/store/use-project";
// local imports
import { workItemTypeStore } from "./store";

/** The type store, with the types of the user's projects in the workspace loaded. Read it inside an observer. */
export function useWorkItemTypes(workspaceSlug?: string) {
  const params = useParams();
  const slug = workspaceSlug ?? params.workspaceSlug?.toString();
  useEffect(() => {
    if (slug) void workItemTypeStore.fetchWorkspaceTypes(slug);
  }, [slug]);
  return workItemTypeStore;
}

/** Whether the project (the one in the URL when none is given) has work item types on. */
export function useIsWorkItemTypesEnabled(projectId?: string | null): boolean {
  const params = useParams();
  const { getProjectById } = useProject();
  const id = projectId ?? params.projectId?.toString();
  return Boolean(id && getProjectById(id)?.is_issue_type_enabled);
}
