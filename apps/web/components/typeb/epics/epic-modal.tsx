/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: epics (see TYPEB_CHANGES.md). Creating and editing an epic: the work item modal, with the project's epic
// type set and the Epics page's list refreshed afterwards.

import { observer } from "mobx-react";
import { useParams } from "next/navigation";
import { useTranslation } from "@plane/i18n";
import type { TIssue } from "@plane/types";
import { EIssuesStoreType } from "@plane/types";
// components
import { CreateUpdateIssueModal } from "@/components/issues/issue-modal/modal";
// hooks
import { useIssues } from "@/hooks/store/use-issues";
// local imports
import { useEpicType } from "./hooks";

export type TEpicModalProps = {
  data?: Partial<TIssue>;
  isOpen: boolean;
  onClose: () => void;
  beforeFormSubmit?: () => Promise<void>;
  onSubmit?: (res: TIssue) => Promise<void>;
  fetchIssueDetails?: boolean;
  primaryButtonText?: {
    default: string;
    loading: string;
  };
  isProjectSelectionDisabled?: boolean;
};

export const EpicModal = observer(function EpicModal(props: TEpicModalProps) {
  const { data, isOpen, onClose, onSubmit, ...rest } = props;
  const { workspaceSlug, projectId: routerProjectId } = useParams();
  const { t } = useTranslation();
  const projectId = data?.project_id ?? routerProjectId?.toString();
  const epicType = useEpicType(projectId, workspaceSlug?.toString());
  const { issues: epics } = useIssues(EIssuesStoreType.EPIC);

  if (!isOpen || !projectId) return null;

  return (
    <CreateUpdateIssueModal
      {...rest}
      isOpen={isOpen}
      onClose={onClose}
      storeType={EIssuesStoreType.EPIC}
      data={{ ...data, project_id: projectId, type_id: data?.type_id ?? epicType?.id }}
      modalTitle={data?.id ? undefined : t("epic.new")}
      isProjectSelectionDisabled
      onSubmit={async (response) => {
        // The epic store lists epics; the modal created this one through the work items' store.
        if (workspaceSlug)
          await epics.fetchIssuesWithExistingPagination(workspaceSlug.toString(), projectId, "mutation");
        await onSubmit?.(response);
      }}
    />
  );
});
