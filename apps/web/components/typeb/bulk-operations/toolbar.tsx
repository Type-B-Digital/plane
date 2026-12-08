/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useRef, useState } from "react";
import type { ReactElement } from "react";
import { observer } from "mobx-react";
import { useParams } from "next/navigation";
// plane imports
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { Tooltip } from "@makeplane/propel/components/tooltip";
import {
  ArchiveOutline,
  CloseOutline,
  DeleteOutline,
  DueDateOutline,
  StartDateOutline,
  SubscribeOutline,
} from "@makeplane/propel/icons";
import { DateSelect } from "@plane/blocks/property-select";
import { setToast } from "@plane/blocks/toast";
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import type { TBulkIssueProperties } from "@plane/types";
import { EIssuesStoreType } from "@plane/types";
import { renderFormattedPayloadDate } from "@plane/utils";
// components
import { CycleSelect } from "@/components/dropdowns/cycle/cycle-select";
import { EstimateSelect } from "@/components/dropdowns/estimate/estimate-select";
import { LabelSelect } from "@/components/dropdowns/label/label-select";
import { MemberSelect } from "@/components/dropdowns/member/member-select";
import { ModuleSelect } from "@/components/dropdowns/module/module-select";
import { PrioritySelect } from "@/components/dropdowns/priority/priority-select";
import { StateSelect } from "@/components/dropdowns/state/state-select";
import { WorkItemTypeSelect } from "@/components/typeb/work-item-types/type-select";
// hooks
import { useCycle } from "@/hooks/store/use-cycle";
import { useIssues } from "@/hooks/store/use-issues";
import { useModule } from "@/hooks/store/use-module";
import { useMultipleSelectStore } from "@/hooks/store/use-multiple-select-store";
import { useProject } from "@/hooks/store/use-project";
import { useUserPermissions, useUserProfile } from "@/hooks/store/user";
import { useIssueStoreType } from "@/hooks/use-issue-layout-store";
import type { TSelectionHelper } from "@/hooks/use-multiple-select";
// services
import { IssueService } from "@/services/issue";
// local imports
import { BulkDeleteModal } from "./delete-modal";
import { getErrorDetailsKey, getErrorMessage, groupWorkItemsByProject } from "./helpers";
import type { TBulkOperationStoreType } from "./use-bulk-operation-status";

const issueService = new IssueService();

/** Properties picked several at a time. They're added to the work items when their dropdown closes. */
type TAddedProperty = "label_ids" | "assignee_ids" | "module_ids";
const NO_ADDED_VALUES: Record<TAddedProperty, string[]> = { label_ids: [], assignee_ids: [], module_ids: [] };

type Props = {
  selectionHelpers: TSelectionHelper;
};

/**
 * The bar shown while work items are selected in the list, spreadsheet or timeline layout. Picking a value changes
 * every selected work item at once: state, priority, dates, estimate and cycle replace theirs; labels, assignees and
 * modules are added to theirs. It also subscribes to, archives or deletes them. The API takes one project's work
 * items per request. The layouts only offer selection inside a project, but should a selection ever span projects,
 * each project gets its own request and the properties that belong to a project (states, labels, cycles...) are off.
 */
export const BulkOperationsToolbar = observer(function BulkOperationsToolbar(props: Props) {
  const { selectionHelpers } = props;
  // router params
  const { workspaceSlug, cycleId, moduleId } = useParams();
  // translation
  const { t } = useTranslation();
  // store hooks. The toolbar only shows where useBulkOperationStatus turns selection on.
  const storeType = useIssueStoreType() as TBulkOperationStoreType;
  const { issues, issueMap } = useIssues(storeType);
  const { selectedEntityIds } = useMultipleSelectStore();
  const { getProjectById } = useProject();
  const { allowPermissions } = useUserPermissions();
  const { data: userProfile } = useUserProfile();
  const { fetchCycleDetails } = useCycle();
  const { fetchModuleDetails } = useModule();
  // states
  const [isUpdating, setIsUpdating] = useState(false);
  const [isDeleteModalOpen, setIsDeleteModalOpen] = useState(false);
  const [addedValues, setAddedValues] = useState(NO_ADDED_VALUES);
  // The added values as of the last change, for the dropdown's close handler.
  const addedValuesRef = useRef(addedValues);
  // derived values
  const slug = workspaceSlug?.toString();
  const groups = groupWorkItemsByProject(selectedEntityIds, (id) => issueMap[id]);
  const projectIds = Object.keys(groups);
  const count = projectIds.reduce((total, projectId) => total + groups[projectId].length, 0);
  const projectId = projectIds.length === 1 ? projectIds[0] : undefined;
  const project = projectId ? getProjectById(projectId) : undefined;
  const hasRoleInEveryProject = (roles: EUserPermissions[]) =>
    projectIds.length > 0 && projectIds.every((id) => allowPermissions(roles, EUserPermissionsLevel.PROJECT, slug, id));
  // The API's rules: admins and members change cycles and modules and archive; admins delete.
  const canPlan = hasRoleInEveryProject([EUserPermissions.ADMIN, EUserPermissions.MEMBER]);
  const canDelete = hasRoleInEveryProject([EUserPermissions.ADMIN]);
  const isDisabled = isUpdating || count === 0;
  const projectPropertyHint = projectId ? undefined : t("bulk_operations.toolbar.one_project_only");

  /** Runs `action` for each project's work items, and returns the first failure, if any. */
  const forEachProject = async (action: (projectId: string, issueIds: string[]) => Promise<unknown>) => {
    const results = await Promise.allSettled(projectIds.map((id) => action(id, groups[id])));
    const failed = results.find((result): result is PromiseRejectedResult => result.status === "rejected");
    return failed ? { error: failed.reason as unknown } : undefined;
  };

  const showError = (error: unknown) => {
    const detailsKey = getErrorDetailsKey(error);
    setToast(
      detailsKey
        ? {
            type: "error",
            title: t(`bulk_operations.error_details.${detailsKey}.title`),
            message: t(`bulk_operations.error_details.${detailsKey}.message`),
          }
        : {
            type: "error",
            title: t("toast.error"),
            message: getErrorMessage(error) ?? t("bulk_operations.toast.failed"),
          }
    );
  };

  const run = async (
    action: (projectId: string, issueIds: string[]) => Promise<unknown>,
    successMessage: string,
    clearSelection = false
  ) => {
    if (!slug || isDisabled) return;
    setIsUpdating(true);
    const failure = await forEachProject(action);
    setIsUpdating(false);
    if (failure) {
      showError(failure.error);
      return;
    }
    setToast({ type: "success", title: t("toast.success"), message: successMessage });
    if (clearSelection) selectionHelpers.handleClearSelection();
  };

  const handleUpdate = (properties: Partial<TBulkIssueProperties>) =>
    run(
      async (id, issueIds) => {
        if (!slug) return;
        await issues.bulkUpdateProperties(slug, id, { issue_ids: issueIds, properties });
        // As a single edit does in a cycle's or module's layout: work items moved to another cycle leave this one's
        // list, and the cycle's or module's progress is fetched again.
        if (storeType === EIssuesStoreType.CYCLE && cycleId) {
          if ("cycle_id" in properties && properties.cycle_id !== cycleId.toString())
            issueIds.forEach((issueId) => issues.removeIssueFromList(issueId));
          void fetchCycleDetails(slug, id, cycleId.toString());
        }
        if (storeType === EIssuesStoreType.MODULE && moduleId) void fetchModuleDetails(slug, id, moduleId.toString());
      },
      t("bulk_operations.toast.updated", { count })
    );

  const setAddedValue = (property: TAddedProperty, ids: string[]) => {
    addedValuesRef.current = { ...addedValuesRef.current, [property]: ids };
    setAddedValues(addedValuesRef.current);
  };

  /** Adds the values picked in a multi-select to the work items once its dropdown closes. */
  const applyAddedValue = (property: TAddedProperty) => {
    const ids = addedValuesRef.current[property];
    setAddedValue(property, []);
    if (ids.length > 0) void handleUpdate({ [property]: ids });
  };

  const handleSubscribe = () =>
    run(
      (id, issueIds) =>
        slug ? issueService.bulkSubscribeIssues(slug, id, { issue_ids: issueIds }) : Promise.resolve(),
      t("bulk_operations.toast.subscribed", { count })
    );

  const handleArchive = () =>
    run(
      (id, issueIds) => (slug ? issues.archiveBulkIssues(slug, id, issueIds) : Promise.resolve()),
      t("bulk_operations.toast.archived", { count }),
      true
    );

  const handleDelete = () =>
    run(
      (id, issueIds) => (slug ? issues.removeBulkIssues(slug, id, issueIds) : Promise.resolve()),
      t("bulk_operations.toast.deleted", { count }),
      true
    );

  /** A property that belongs to one project, with the reason it's off when the selection spans several. */
  const withProjectHint = (element: ReactElement) =>
    projectPropertyHint ? (
      <Tooltip label={projectPropertyHint}>
        <span className="inline-flex">{element}</span>
      </Tooltip>
    ) : (
      element
    );

  return (
    <div
      role="toolbar"
      aria-label={t("bulk_operations.toolbar.label")}
      className="flex max-w-full items-center gap-2 overflow-x-auto rounded-lg border border-subtle bg-surface-1 px-3 py-2 shadow-raised-200"
    >
      <div className="flex shrink-0 items-center gap-1 pr-1">
        <IconButton
          variant="ghost"
          size="sm"
          icon={<Icon icon={CloseOutline} />}
          aria-label={t("bulk_operations.toolbar.clear_selection")}
          onClick={selectionHelpers.handleClearSelection}
        />
        <span className="text-body-xs-medium whitespace-nowrap text-primary">
          {t("bulk_operations.toolbar.selected", { count })}
        </span>
      </div>
      <div className="h-5 w-px shrink-0 bg-layer-3" />
      <div className="flex shrink-0 items-center gap-1.5">
        {withProjectHint(
          <StateSelect
            projectId={projectId}
            value={null}
            onChange={(stateId) => void handleUpdate({ state_id: stateId })}
            variant="pill-md"
            placeholder={t("common.state")}
            disabled={isDisabled || !projectId}
          />
        )}
        {projectId && project?.is_issue_type_enabled && (
          <WorkItemTypeSelect
            projectId={projectId}
            value={null}
            onChange={(typeId) => void handleUpdate({ type_id: typeId })}
            variant="pill-md"
            disabled={isDisabled}
          />
        )}
        <PrioritySelect
          value={null}
          onChange={(priority) => void handleUpdate({ priority })}
          variant="pill-md"
          placeholder={t("common.priority")}
          disabled={isDisabled}
        />
        {withProjectHint(
          <MemberSelect
            projectId={projectId}
            multiple
            value={addedValues.assignee_ids}
            onChange={(ids) => setAddedValue("assignee_ids", ids)}
            onClose={() => applyAddedValue("assignee_ids")}
            variant="pill-md"
            placeholder={t("common.assignees")}
            disabled={isDisabled || !projectId}
          />
        )}
        {withProjectHint(
          <LabelSelect
            projectId={projectId}
            value={addedValues.label_ids}
            onChange={(ids) => setAddedValue("label_ids", ids)}
            onClose={() => applyAddedValue("label_ids")}
            variant="pill-md"
            placeholder={t("common.labels")}
            disabled={isDisabled || !projectId}
          />
        )}
        <DateSelect
          value={null}
          onChange={(date) => {
            const startDate = renderFormattedPayloadDate(date);
            if (startDate) void handleUpdate({ start_date: startDate });
          }}
          variant="pill-md"
          icon={<StartDateOutline />}
          placeholder={t("common.order_by.start_date")}
          weekStartsOn={userProfile?.start_of_the_week}
          disabled={isDisabled}
        />
        <DateSelect
          value={null}
          onChange={(date) => {
            const targetDate = renderFormattedPayloadDate(date);
            if (targetDate) void handleUpdate({ target_date: targetDate });
          }}
          variant="pill-md"
          icon={<DueDateOutline />}
          placeholder={t("common.order_by.due_date")}
          weekStartsOn={userProfile?.start_of_the_week}
          disabled={isDisabled}
        />
        {(!projectId || project?.estimate) &&
          withProjectHint(
            <EstimateSelect
              projectId={projectId}
              value={null}
              onChange={(estimatePoint) => void handleUpdate({ estimate_point: estimatePoint })}
              variant="pill-md"
              placeholder={t("common.estimate")}
              disabled={isDisabled || !projectId}
            />
          )}
        {(!projectId || project?.cycle_view) &&
          withProjectHint(
            <CycleSelect
              projectId={projectId}
              value={null}
              onChange={(nextCycleId) => void handleUpdate({ cycle_id: nextCycleId })}
              variant="pill-md"
              placeholder={t("common.cycle")}
              disabled={isDisabled || !projectId || !canPlan}
            />
          )}
        {(!projectId || project?.module_view) &&
          withProjectHint(
            <ModuleSelect
              projectId={projectId}
              multiple
              value={addedValues.module_ids}
              onChange={(ids) => setAddedValue("module_ids", ids)}
              onClose={() => applyAddedValue("module_ids")}
              variant="pill-md"
              placeholder={t("common.modules")}
              disabled={isDisabled || !projectId || !canPlan}
            />
          )}
      </div>
      <div className="h-5 w-px shrink-0 bg-layer-3" />
      <div className="flex shrink-0 items-center gap-1">
        <IconButton
          variant="ghost"
          size="sm"
          icon={<Icon icon={SubscribeOutline} />}
          aria-label={t("common.actions.subscribe")}
          onClick={() => void handleSubscribe()}
          disabled={isDisabled}
        />
        {canPlan && (
          <IconButton
            variant="ghost"
            size="sm"
            icon={<Icon icon={ArchiveOutline} />}
            aria-label={t("common.archive")}
            onClick={() => void handleArchive()}
            disabled={isDisabled}
          />
        )}
        {canDelete && (
          <IconButton
            variant="ghost"
            size="sm"
            icon={<Icon icon={DeleteOutline} />}
            aria-label={t("common.delete")}
            onClick={() => setIsDeleteModalOpen(true)}
            disabled={isDisabled}
          />
        )}
      </div>
      <BulkDeleteModal
        isOpen={isDeleteModalOpen}
        count={count}
        onClose={() => setIsDeleteModalOpen(false)}
        onConfirm={handleDelete}
      />
    </div>
  );
});
