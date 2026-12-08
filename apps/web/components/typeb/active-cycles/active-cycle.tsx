/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { Collapsible } from "@base-ui/react/collapsible";
import { observer } from "mobx-react";
// plane imports
import { Row } from "@plane/blocks/layout";
// components
import { ActiveCycleStats } from "@/components/cycles/active-cycle/cycle-stats";
import { ActiveCycleProductivity } from "@/components/cycles/active-cycle/productivity";
import { ActiveCycleProgress } from "@/components/cycles/active-cycle/progress";
import { CycleListProjectGroupHeader } from "@/components/cycles/list/cycle-list-project-group-header";
import { CyclesListItem } from "@/components/cycles/list/cycles-list-item";
// local imports
import { useWorkspaceActiveCycle } from "./use-workspace-active-cycle";

type TWorkspaceActiveCycleProps = {
  workspaceSlug: string;
  projectId: string;
  cycleId: string;
};

// A project's active cycle, as on its Cycles page (components/cycles/active-cycle/root.tsx). Mounted only while its
// project group is open, so a closed group loads nothing.
const WorkspaceActiveCycleDetails = observer(function WorkspaceActiveCycleDetails(props: TWorkspaceActiveCycleProps) {
  const { workspaceSlug, projectId, cycleId } = props;
  const { cycle, cycleIssueDetails, handleFiltersUpdate } = useWorkspaceActiveCycle(props);

  return (
    <div className="flex flex-col border-b border-subtle">
      <CyclesListItem
        cycleId={cycleId}
        workspaceSlug={workspaceSlug}
        projectId={projectId}
        className="!border-b-transparent"
      />
      <Row className="bg-surface-1 pt-3 pb-6">
        <div className="grid grid-cols-1 gap-3 bg-surface-1 lg:grid-cols-2 xl:grid-cols-3">
          <ActiveCycleProgress
            handleFiltersUpdate={handleFiltersUpdate}
            projectId={projectId}
            workspaceSlug={workspaceSlug}
            cycle={cycle}
          />
          <ActiveCycleProductivity workspaceSlug={workspaceSlug} projectId={projectId} cycle={cycle} />
          <ActiveCycleStats
            workspaceSlug={workspaceSlug}
            projectId={projectId}
            cycle={cycle}
            cycleId={cycleId}
            handleFiltersUpdate={handleFiltersUpdate}
            cycleIssueDetails={cycleIssueDetails}
          />
        </div>
      </Row>
    </div>
  );
});

/** One active cycle on the workspace's Active cycles page, under its project's name. */
export const WorkspaceActiveCycle = observer(function WorkspaceActiveCycle(props: TWorkspaceActiveCycleProps) {
  const { projectId } = props;
  // states
  const [isExpanded, setIsExpanded] = useState(true);

  return (
    <Collapsible.Root open={isExpanded} onOpenChange={setIsExpanded} className="flex flex-shrink-0 flex-col">
      <Collapsible.Trigger className="sticky top-0 z-[2] w-full flex-shrink-0 cursor-pointer border-b border-subtle bg-layer-1">
        <CycleListProjectGroupHeader projectId={projectId} isExpanded={isExpanded} />
      </Collapsible.Trigger>
      <Collapsible.Panel>
        <WorkspaceActiveCycleDetails {...props} />
      </Collapsible.Panel>
    </Collapsible.Root>
  );
});
