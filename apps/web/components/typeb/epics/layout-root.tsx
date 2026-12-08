/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: epics (see TYPEB_CHANGES.md). A project's epics, in Plane's list layout with the epic store, which reads
// the API's epics/ endpoint (plane/typeb/app/epics.py).

import { observer } from "mobx-react";
import { useParams } from "next/navigation";
import useSWR from "swr";
import { Spinner } from "@plane/blocks/spinner";
import { EIssuesStoreType } from "@plane/types";
// components
import { ListLayout } from "@/components/issues/issue-layouts/list/roots/project-root";
import { IssuePeekOverview } from "@/components/issues/peek-overview";
// hooks
import { useIssues } from "@/hooks/store/use-issues";
import { IssuesStoreContext } from "@/hooks/use-issue-layout-store";
// local imports
import { useEpicType } from "./hooks";

export const EpicsLayoutRoot = observer(function EpicsLayoutRoot() {
  const { workspaceSlug: routerWorkspaceSlug, projectId: routerProjectId } = useParams();
  const workspaceSlug = routerWorkspaceSlug?.toString();
  const projectId = routerProjectId?.toString();
  const { issues, issuesFilter } = useIssues(EIssuesStoreType.EPIC);
  // Loads the workspace's types, so the list knows which type is the epic type.
  useEpicType(projectId, workspaceSlug);

  // Epics keep display settings (grouping, ordering) of their own, apart from the work items list's; the layout is
  // always a list.
  useSWR(
    workspaceSlug && projectId ? `TYPEB_PROJECT_EPICS_${workspaceSlug}_${projectId}` : null,
    async () => {
      if (workspaceSlug && projectId) await issuesFilter?.fetchFilters(workspaceSlug, projectId);
    },
    { revalidateIfStale: false, revalidateOnFocus: false }
  );

  if (!workspaceSlug || !projectId || !issuesFilter?.getIssueFilters(projectId)) return null;
  return (
    <IssuesStoreContext.Provider value={EIssuesStoreType.EPIC}>
      <div className="relative flex h-full w-full flex-col overflow-hidden">
        <div className="relative h-full w-full overflow-auto bg-surface-1">
          {issues?.getIssueLoader() === "mutation" && (
            <div className="shadow-sm fixed top-[70px] right-[20px] z-50 flex h-[40px] w-[40px] items-center justify-center rounded-sm bg-layer-1">
              <Spinner className="h-4 w-4" />
            </div>
          )}
          <ListLayout />
        </div>
        <IssuePeekOverview />
      </div>
    </IssuesStoreContext.Provider>
  );
});
