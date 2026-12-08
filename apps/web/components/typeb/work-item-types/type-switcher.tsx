/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: work item types (see TYPEB_CHANGES.md). The type picker before the ID in a work item's peek and detail views.

import { observer } from "mobx-react";
import { useParams } from "next/navigation";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import { workItemTypeErrorMessage } from "@plane/services";
// components
import { IssueIdentifier } from "@/components/issues/issue-detail/issue-identifier";
// hooks
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
import { useProject } from "@/hooks/store/use-project";
// local imports
import { useWorkItemTypes } from "./hooks";
import { WorkItemTypeLogo } from "./type-icon";
import { WorkItemTypeSelect } from "./type-select";

type Props = {
  issueId: string;
  disabled: boolean;
};

export const WorkItemTypeSwitcher = observer(function WorkItemTypeSwitcher(props: Props) {
  const { issueId, disabled } = props;
  const { workspaceSlug } = useParams();
  const { t } = useTranslation();
  const {
    issue: { getIssueById },
    updateIssue,
  } = useIssueDetail();
  const { getProjectById } = useProject();
  const { getTypeById } = useWorkItemTypes(workspaceSlug?.toString());
  const issue = getIssueById(issueId);

  if (!issue || !issue.project_id) return null;
  const projectId = issue.project_id;
  const typesOn = Boolean(getProjectById(projectId)?.is_issue_type_enabled);
  const currentType = getTypeById(issue.type_id);

  const changeType = async (typeId: string) => {
    if (!workspaceSlug) return;
    try {
      await updateIssue(workspaceSlug.toString(), projectId, issueId, { type_id: typeId });
    } catch (error) {
      setToast({
        type: "error",
        title: t("work_item_types.update.toast.error.title"),
        message: workItemTypeErrorMessage(error) ?? t("work_item_types.typeb.change_error"),
      });
    }
  };

  return (
    <div className="flex items-center gap-2">
      {currentType?.is_epic ? (
        // An epic stays an epic: its type isn't changed from here.
        <span className="flex items-center gap-1.5 text-body-xs-medium text-secondary">
          <WorkItemTypeLogo logo={currentType.logo_props} size={16} />
          {currentType.name}
        </span>
      ) : (
        typesOn && (
          <WorkItemTypeSelect
            projectId={projectId}
            value={issue.type_id}
            onChange={(typeId) => void changeType(typeId)}
            variant="pill-sm"
            disabled={disabled}
          />
        )
      )}
      <IssueIdentifier
        issueId={issueId}
        projectId={projectId}
        size="md"
        enableClickToCopyIdentifier
        displayProperties={{ key: true, issue_type: false }}
      />
    </div>
  );
});
