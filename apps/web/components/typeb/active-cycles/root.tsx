/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
import useSWR from "swr";
import useSWRInfinite from "swr/infinite";
// plane imports
import { Button } from "@makeplane/propel/components/button";
import { EmptyStateDetailed } from "@plane/blocks/empty-state";
import { ContentWrapper, ERowVariant } from "@plane/blocks/layout";
import { WORKSPACE_ESTIMATES } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import type { IWorkspaceActiveCyclesResponse } from "@plane/types";
// components
import { ListLayout } from "@/components/core/list";
import { CyclePeekOverview } from "@/components/cycles/cycle-peek-overview";
import { CycleModuleListLayoutLoader } from "@/components/ui/loader/cycle-module-list-loader";
// hooks
import { useProjectEstimates } from "@/hooks/store/estimates";
import { useCycle } from "@/hooks/store/use-cycle";
// local imports
import { WorkspaceActiveCycle } from "./active-cycle";

const PER_PAGE = 10;

type TPageKey = [string, string, string];

type Props = {
  workspaceSlug: string;
};

/**
 * Every active cycle in the workspace, from the projects the user is a member of, grouped under each project's name
 * and shown as on the project's Cycles page. Ten at a time.
 */
export const WorkspaceActiveCyclesRoot = observer(function WorkspaceActiveCyclesRoot(props: Props) {
  const { workspaceSlug } = props;
  // plane hooks
  const { t } = useTranslation();
  // store hooks
  const { fetchWorkspaceActiveCycles } = useCycle();
  const { getWorkspaceEstimates } = useProjectEstimates();

  // Each project's estimate, which says whether its cycles' estimate totals are points or minutes (time estimates)
  useSWR(WORKSPACE_ESTIMATES(workspaceSlug), () => getWorkspaceEstimates(workspaceSlug), {
    revalidateIfStale: false,
    revalidateOnFocus: false,
  });

  const getKey = (pageIndex: number, previousPage: IWorkspaceActiveCyclesResponse | null): TPageKey | null => {
    if (previousPage && !previousPage.next_page_results) return null;
    const cursor = previousPage ? previousPage.next_cursor : `${PER_PAGE}:0:0`;
    return ["WORKSPACE_ACTIVE_CYCLES", workspaceSlug, cursor];
  };
  const { data, size, setSize, isValidating } = useSWRInfinite(
    getKey,
    ([, slug, cursor]: TPageKey) => fetchWorkspaceActiveCycles(slug, cursor, PER_PAGE),
    { revalidateOnFocus: false, revalidateFirstPage: false }
  );

  if (!data) return <CycleModuleListLayoutLoader />;

  const cycles = data.flatMap((page) => page.results);
  const hasMore = data[data.length - 1]?.next_page_results ?? false;
  const isLoadingMore = isValidating && size > data.length;

  if (cycles.length === 0)
    return (
      <div className="h-full place-items-center">
        <EmptyStateDetailed
          assetKey="cycle"
          title={t("workspace_empty_state.active_cycles.title")}
          description={t("workspace_empty_state.active_cycles.description")}
        />
      </div>
    );

  return (
    <ContentWrapper variant={ERowVariant.HUGGING} className="flex-row">
      <ListLayout>
        {cycles.map((cycle) => (
          <WorkspaceActiveCycle
            key={cycle.id}
            workspaceSlug={workspaceSlug}
            projectId={cycle.project_id}
            cycleId={cycle.id}
          />
        ))}
        {hasMore && (
          <div className="flex justify-center py-4">
            <Button
              variant="ghost"
              size="sm"
              stretch="auto"
              label={t("common.load_more")}
              loading={isLoadingMore}
              onClick={() => void setSize(size + 1)}
            />
          </div>
        )}
      </ListLayout>
      <CyclePeekOverview workspaceSlug={workspaceSlug} />
    </ContentWrapper>
  );
});
