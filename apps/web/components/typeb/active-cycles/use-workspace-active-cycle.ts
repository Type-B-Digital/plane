/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback } from "react";
import { useRouter } from "next/navigation";
import useSWR from "swr";
// plane imports
import { CYCLE_ISSUES_WITH_PARAMS } from "@plane/constants";
import type { TWorkItemFilterCondition } from "@plane/shared-state";
import { EIssuesStoreType } from "@plane/types";
// hooks
import { useCycle } from "@/hooks/store/use-cycle";
import { useIssues } from "@/hooks/store/use-issues";
import { useWorkItemFilters } from "@/hooks/store/work-item-filters/use-work-item-filters";

type TWorkspaceActiveCycle = {
  workspaceSlug: string;
  projectId: string;
  cycleId: string;
};

/**
 * What a project's active cycle loads (see components/cycles/active-cycle/use-cycles-details.ts), for one cycle on
 * the workspace's Active cycles page. Its progress and both burndowns come in one request, cycle-progress, rather than
 * three, as the page loads every active cycle at once.
 */
export const useWorkspaceActiveCycle = ({ workspaceSlug, projectId, cycleId }: TWorkspaceActiveCycle) => {
  // router
  const router = useRouter();
  // store hooks
  const {
    issuesFilter: { updateFilterExpression },
    issues: { getActiveCycleById, fetchActiveCycleIssues },
  } = useIssues(EIssuesStoreType.CYCLE);
  const { updateFilterExpressionFromConditions } = useWorkItemFilters();
  const { getCycleById, fetchActiveCycleProgressPro } = useCycle();
  // derived values
  const cycle = getCycleById(cycleId);

  useSWR(
    `WORKSPACE_ACTIVE_CYCLE_PROGRESS_${cycleId}`,
    () => fetchActiveCycleProgressPro(workspaceSlug, projectId, cycleId),
    { revalidateIfStale: false, revalidateOnFocus: false }
  );
  useSWR(
    CYCLE_ISSUES_WITH_PARAMS(cycleId, { priority: "urgent,high" }),
    () => fetchActiveCycleIssues(workspaceSlug, projectId, 30, cycleId),
    { revalidateIfStale: false, revalidateOnFocus: false }
  );

  const cycleIssueDetails = getActiveCycleById(cycleId);

  const handleFiltersUpdate = useCallback(
    async (conditions: TWorkItemFilterCondition[]) => {
      await updateFilterExpressionFromConditions(
        EIssuesStoreType.CYCLE,
        cycleId,
        conditions,
        updateFilterExpression.bind(updateFilterExpression, workspaceSlug, projectId, cycleId)
      );

      router.push(`/${workspaceSlug}/projects/${projectId}/cycles/${cycleId}`);
    },
    [workspaceSlug, projectId, cycleId, updateFilterExpressionFromConditions, updateFilterExpression, router]
  );

  return { cycle, cycleIssueDetails, handleFiltersUpdate };
};
