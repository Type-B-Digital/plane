/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: work logs (time tracking). See TYPEB_CHANGES.md.

import { useState } from "react";
import { observer } from "mobx-react";
// plane imports
import { Button } from "@makeplane/propel/components/button";
import { Icon } from "@makeplane/propel/components/icon";
import { AddOutline } from "@makeplane/propel/icons";
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import { setToast } from "@plane/blocks/toast";
import { formatDuration } from "@plane/services";
import type { TWorkLog, TWorkLogPayload } from "@plane/services";
// components
import { IssueDetailSidebarGroup } from "@/components/issues/issue-detail/sidebar-group";
// hooks
import { useProject } from "@/hooks/store/use-project";
import { useUser, useUserPermissions } from "@/hooks/store/user";
// local imports
import { useWorkLogs, workLogErrorMessage, workLogService } from "./use-work-logs";
import { WorkLogForm } from "./work-log-form";
import { WorkLogItem } from "./work-log-item";

type Props = {
  workspaceSlug: string;
  projectId: string;
  workItemId: string;
};

/**
 * The work item's time: the total logged, everyone's logs, and a form to log more. Shown only where the project has
 * time tracking on. Admins and members log time; people change their own logs, and project admins anyone's.
 */
export const WorkItemTimeTracking = observer(function WorkItemTimeTracking(props: Props) {
  const { workspaceSlug, projectId, workItemId } = props;
  const { t } = useTranslation();
  // store hooks
  const { getProjectById } = useProject();
  const { data: currentUser } = useUser();
  const { allowPermissions } = useUserPermissions();
  // states
  const [isLogging, setIsLogging] = useState(false);
  // derived values
  const isEnabled = !!getProjectById(projectId)?.is_time_tracking_enabled;
  const { data: workLogs, isLoading, mutate } = useWorkLogs(workspaceSlug, projectId, workItemId, isEnabled);
  if (!isEnabled) return null;

  const isAdmin = allowPermissions([EUserPermissions.ADMIN], EUserPermissionsLevel.PROJECT, workspaceSlug, projectId);
  const canLogTime = allowPermissions(
    [EUserPermissions.ADMIN, EUserPermissions.MEMBER],
    EUserPermissionsLevel.PROJECT,
    workspaceSlug,
    projectId
  );
  const total = (workLogs ?? []).reduce((sum, workLog) => sum + workLog.duration, 0);

  const showError = (error: unknown) =>
    setToast({
      type: "error",
      title: t("work_logs.toasts.error_title"),
      message: workLogErrorMessage(error) ?? t("work_logs.toasts.error_message"),
    });

  const handleCreate = async (payload: TWorkLogPayload) => {
    try {
      const created = await workLogService.create(workspaceSlug, projectId, workItemId, payload);
      // Fetched again rather than placed here: the list is ordered by day worked.
      await mutate();
      setIsLogging(false);
      setToast({
        type: "success",
        title: t("work_logs.toasts.logged", { duration: formatDuration(created.duration) }),
      });
    } catch (error) {
      showError(error);
    }
  };

  const handleUpdate = async (workLog: TWorkLog, payload: TWorkLogPayload) => {
    try {
      await workLogService.update(workspaceSlug, projectId, workItemId, workLog.id, payload);
      await mutate();
      setToast({ type: "success", title: t("work_logs.toasts.updated") });
    } catch (error) {
      showError(error);
      throw error;
    }
  };

  const handleDelete = async (workLog: TWorkLog) => {
    try {
      await workLogService.remove(workspaceSlug, projectId, workItemId, workLog.id);
      await mutate((current) => (current ?? []).filter((item) => item.id !== workLog.id), { revalidate: false });
      setToast({ type: "success", title: t("work_logs.toasts.deleted") });
    } catch (error) {
      showError(error);
    }
  };

  return (
    <>
      <div className="w-full border-t border-subtle" />
      <IssueDetailSidebarGroup label={t("work_logs.title")}>
        <div className="flex items-center justify-between gap-2">
          <span className="text-body-xs-regular text-secondary">
            {isLoading ? t("common.loading") : t("work_logs.total_logged", { duration: formatDuration(total) })}
          </span>
          {canLogTime && !isLogging && (
            <Button
              stretch="auto"
              variant="secondary"
              size="sm"
              icon={<Icon icon={AddOutline} />}
              label={t("work_logs.log_time")}
              onClick={() => setIsLogging(true)}
            />
          )}
        </div>
        {isLogging && <WorkLogForm onSubmit={handleCreate} onCancel={() => setIsLogging(false)} />}
        {workLogs && workLogs.length > 0 ? (
          <ul className="flex flex-col gap-1">
            {workLogs.map((workLog) => (
              <WorkLogItem
                key={workLog.id}
                workLog={workLog}
                canChange={isAdmin || (canLogTime && workLog.logged_by === currentUser?.id)}
                onUpdate={handleUpdate}
                onDelete={handleDelete}
              />
            ))}
          </ul>
        ) : (
          !isLoading && !isLogging && <p className="text-caption-sm-regular text-tertiary">{t("work_logs.empty")}</p>
        )}
      </IssueDetailSidebarGroup>
    </>
  );
});
