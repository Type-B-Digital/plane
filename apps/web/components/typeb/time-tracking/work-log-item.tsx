/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: work logs (time tracking). See TYPEB_CHANGES.md.

import { useState } from "react";
import { observer } from "mobx-react";
// plane imports
import { Avatar } from "@makeplane/propel/components/avatar";
import { Button } from "@makeplane/propel/components/button";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { Menu, MenuContent, MenuItem, MenuTrigger } from "@makeplane/propel/components/menu";
import { DeleteOutline, EditOutline, MoreHorizontalOutline } from "@makeplane/propel/icons";
import { useTranslation } from "@plane/i18n";
import { formatDuration } from "@plane/services";
import type { TWorkLog, TWorkLogPayload } from "@plane/services";
import { getFileURL, renderFormattedDate } from "@plane/utils";
// hooks
import { useMember } from "@/hooks/store/use-member";
// local imports
import { WorkLogForm } from "./work-log-form";

type Props = {
  workLog: TWorkLog;
  canChange: boolean;
  onUpdate: (workLog: TWorkLog, payload: TWorkLogPayload) => Promise<void>;
  onDelete: (workLog: TWorkLog) => Promise<void>;
};

/** One log: who, how long, which day and what for, with edit and delete for those allowed. */
export const WorkLogItem = observer(function WorkLogItem(props: Props) {
  const { workLog, canChange, onUpdate, onDelete } = props;
  const { t } = useTranslation();
  const { getUserDetails } = useMember();
  // states
  const [mode, setMode] = useState<"view" | "edit" | "confirm-delete">("view");
  const [isDeleting, setIsDeleting] = useState(false);
  // derived values
  const member = getUserDetails(workLog.logged_by);
  const name = member?.display_name ?? t("work_logs.former_member");

  if (mode === "edit")
    return (
      <WorkLogForm
        workLog={workLog}
        onSubmit={async (payload) => {
          await onUpdate(workLog, payload);
          setMode("view");
        }}
        onCancel={() => setMode("view")}
      />
    );

  return (
    <li className="flex flex-col gap-2 rounded-lg px-2 py-1.5 hover:bg-layer-1">
      <div className="flex items-start gap-2">
        <span className="pt-0.5">
          <Avatar alt={name} fallback={name[0]?.toUpperCase()} size="2xs" src={getFileURL(member?.avatar_url ?? "")} />
        </span>
        <div className="flex min-w-0 grow flex-col gap-0.5">
          <div className="flex items-baseline justify-between gap-2">
            <span className="truncate text-body-xs-medium text-primary">{name}</span>
            <span className="shrink-0 text-body-xs-semibold text-primary">{formatDuration(workLog.duration)}</span>
          </div>
          <span className="text-caption-sm-regular text-tertiary">{renderFormattedDate(workLog.logged_at)}</span>
          {workLog.description && (
            <p className="text-body-xs-regular break-words whitespace-pre-wrap text-secondary">{workLog.description}</p>
          )}
        </div>
        {canChange && mode === "view" && (
          <Menu>
            <MenuTrigger
              render={
                <IconButton
                  variant="ghost"
                  size="sm"
                  aria-label={t("work_logs.entry_actions")}
                  icon={<Icon icon={MoreHorizontalOutline} />}
                />
              }
            />
            <MenuContent side="bottom" align="end">
              <MenuItem
                icon={<Icon icon={EditOutline} />}
                label={t("common.actions.edit")}
                onClick={() => setMode("edit")}
              />
              <MenuItem
                icon={<Icon icon={DeleteOutline} />}
                label={t("common.actions.delete")}
                onClick={() => setMode("confirm-delete")}
              />
            </MenuContent>
          </Menu>
        )}
      </div>
      {mode === "confirm-delete" && (
        <div className="flex items-center justify-end gap-2">
          <span className="grow text-body-xs-regular text-secondary">{t("work_logs.delete_confirm")}</span>
          <Button
            stretch="auto"
            variant="secondary"
            size="sm"
            label={t("common.cancel")}
            onClick={() => setMode("view")}
            disabled={isDeleting}
          />
          <Button
            stretch="auto"
            variant="danger"
            size="sm"
            label={t("common.actions.delete")}
            loading={isDeleting}
            onClick={() => {
              setIsDeleting(true);
              void onDelete(workLog).finally(() => {
                setIsDeleting(false);
                setMode("view");
              });
            }}
          />
        </div>
      )}
    </li>
  );
});
