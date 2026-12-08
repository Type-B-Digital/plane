/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: work item types (see TYPEB_CHANGES.md). Shown before a work item's ID wherever the app shows the ID.

import { useEffect } from "react";
import { observer } from "mobx-react";
import { useParams } from "next/navigation";
import { Tooltip } from "@makeplane/propel/components/tooltip";
import type { IIssueDisplayProperties, TIssueIdentifierSize } from "@plane/types";
// hooks
import { useProject } from "@/hooks/store/use-project";
// local imports
import { useWorkItemTypes } from "./hooks";
import { WorkItemTypeLogo } from "./type-icon";

const SIZES: Record<TIssueIdentifierSize, number> = { xs: 12, sm: 14, md: 16, lg: 18 };

type Props = {
  typeId: string | null | undefined;
  projectId: string;
  size?: TIssueIdentifierSize;
  displayProperties?: IIssueDisplayProperties;
};

/** The work item's type icon, named in a tooltip, where its project has types on and the layout shows them. */
export const WorkItemTypeIdentifierIcon = observer(function WorkItemTypeIdentifierIcon(props: Props) {
  const { typeId, projectId, size = "sm", displayProperties } = props;
  const { workspaceSlug } = useParams();
  const { getProjectById } = useProject();
  const { getTypeById, fetchUnknownType } = useWorkItemTypes();
  const workItemType = getTypeById(typeId);
  const isKnown = Boolean(workItemType);

  // A type made since the store loaded them: load the project's types again (once per type).
  useEffect(() => {
    if (typeId && !isKnown && workspaceSlug) fetchUnknownType(workspaceSlug.toString(), projectId, typeId);
  }, [typeId, isKnown, workspaceSlug, projectId, fetchUnknownType]);

  // Epics show their icon whether or not the project has types on.
  if (!workItemType || (!workItemType.is_epic && !getProjectById(projectId)?.is_issue_type_enabled)) return null;
  if (displayProperties && displayProperties.issue_type === false) return null;

  return (
    <Tooltip label={workItemType.name}>
      <span className="inline-flex shrink-0" aria-label={workItemType.name}>
        <WorkItemTypeLogo logo={workItemType.logo_props} size={SIZES[size]} />
      </span>
    </Tooltip>
  );
});
