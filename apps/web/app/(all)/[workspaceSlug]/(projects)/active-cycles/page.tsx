/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
import { useParams } from "next/navigation";
// components
import { PageHead } from "@/components/core/page-title";
// hooks
import { useWorkspace } from "@/hooks/store/use-workspace";
// Type B: the real page in place of the upgrade page (see TYPEB_CHANGES.md)
import { WorkspaceActiveCyclesRoot } from "@/components/typeb/active-cycles/root";

function WorkspaceActiveCyclesPage() {
  const { workspaceSlug } = useParams();
  const { currentWorkspace } = useWorkspace();
  // derived values
  const pageTitle = currentWorkspace?.name ? `${currentWorkspace?.name} - Active Cycles` : undefined;

  return (
    <>
      <PageHead title={pageTitle} />
      {workspaceSlug && <WorkspaceActiveCyclesRoot workspaceSlug={workspaceSlug.toString()} />}
    </>
  );
}

export default observer(WorkspaceActiveCyclesPage);
