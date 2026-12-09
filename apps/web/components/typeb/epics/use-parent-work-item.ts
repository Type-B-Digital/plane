/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: epics (see TYPEB_CHANGES.md). Epics aren't loaded with the project's work items, so the work item form
// can't find an epic parent in the store. This fetches a parent the store lacks.

import useSWR from "swr";
import type { TIssue } from "@plane/types";
// hooks
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
// services
import { IssueService } from "@/services/issue";

const issueService = new IssueService();

/**
 * A work item's parent: from the work items store, or fetched when the store lacks it (an epic). A parent is always
 * in the work item's project. Call it inside an observer.
 */
export function useParentWorkItem(
  workspaceSlug: string | undefined,
  projectId: string | null | undefined,
  parentId: string | null | undefined
): TIssue | undefined {
  const {
    issue: { getIssueById },
  } = useIssueDetail();
  const storedParent = parentId ? getIssueById(parentId) : undefined;

  const { data: fetchedParent } = useSWR(
    workspaceSlug && projectId && parentId && !storedParent
      ? ["typeb-parent-work-item", workspaceSlug, projectId, parentId]
      : null,
    () => issueService.retrieve(workspaceSlug ?? "", projectId ?? "", parentId ?? ""),
    { revalidateOnFocus: false, shouldRetryOnError: false }
  );

  return storedParent ?? fetchedParent;
}
