/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: work item types (see TYPEB_CHANGES.md). One type in project settings.

import { useState } from "react";
import { observer } from "mobx-react";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { Switch } from "@makeplane/propel/components/switch";
import { Tooltip } from "@makeplane/propel/components/tooltip";
import { DeleteOutline, EditOutline, StarOutline } from "@makeplane/propel/icons";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import type { TWorkItemType } from "@plane/services";
import { workItemTypeErrorMessage } from "@plane/services";
// components
import { SettingsBoxedControlItem } from "@/components/settings/boxed-control-item";
// local imports
import { workItemTypeStore } from "../store";
import { WorkItemTypeLogo } from "../type-icon";

type Props = {
  workspaceSlug: string;
  projectId: string;
  workItemType: TWorkItemType;
  onEdit: (workItemType: TWorkItemType) => void;
  onDelete: (workItemType: TWorkItemType) => void;
};

export const WorkItemTypeRow = observer(function WorkItemTypeRow(props: Props) {
  const { workspaceSlug, projectId, workItemType, onEdit, onDelete } = props;
  const { t } = useTranslation();
  const [isSaving, setIsSaving] = useState(false);
  const { name } = workItemType;

  const save = async (data: Parameters<typeof workItemTypeStore.update>[3], successMessage: string) => {
    setIsSaving(true);
    try {
      await workItemTypeStore.update(workspaceSlug, projectId, workItemType.id, data);
      setToast({ type: "success", title: t("common.success"), message: successMessage });
    } catch (error) {
      setToast({
        type: "error",
        title: t("work_item_types.update.toast.error.title"),
        message: workItemTypeErrorMessage(error) ?? t("work_item_types.update.toast.error.message.default"),
      });
    } finally {
      setIsSaving(false);
    }
  };

  const badges = (
    <div className="flex items-center gap-1.5">
      {workItemType.is_default && (
        <Tooltip label={t("work_item_types.typeb.default_tooltip")}>
          <span className="rounded-sm bg-accent-subtle px-1.5 py-0.5 text-caption-sm-medium text-accent-primary">
            {t("common.default")}
          </span>
        </Tooltip>
      )}
      {!workItemType.is_active && (
        <span className="rounded-sm bg-layer-3 px-1.5 py-0.5 text-caption-sm-medium text-tertiary">
          {t("work_item_types.typeb.inactive")}
        </span>
      )}
    </div>
  );

  return (
    <SettingsBoxedControlItem
      icon={<WorkItemTypeLogo logo={workItemType.logo_props} size={24} />}
      title={name}
      titleAccessory={badges}
      description={workItemType.description || undefined}
      control={
        <div className="flex items-center gap-1">
          <Tooltip
            label={
              workItemType.is_default
                ? t("work_item_types.settings.cant_set_default_inactive_message")
                : t(workItemType.is_active ? "work_item_types.typeb.deactivate" : "work_item_types.typeb.activate")
            }
          >
            <span className="mr-2 inline-flex">
              <Switch
                size="sm"
                checked={workItemType.is_active}
                disabled={isSaving || workItemType.is_default}
                aria-label={t("common.active")}
                onCheckedChange={(checked) =>
                  void save(
                    { is_active: checked },
                    t(checked ? "work_item_types.typeb.activated_toast" : "work_item_types.typeb.deactivated_toast", {
                      name,
                    })
                  )
                }
              />
            </span>
          </Tooltip>
          {!workItemType.is_default && workItemType.is_active && (
            <IconButton
              variant="ghost"
              size="sm"
              icon={<Icon icon={StarOutline} />}
              aria-label={t("work_item_types.settings.set_as_default")}
              title={t("work_item_types.settings.set_as_default")}
              disabled={isSaving}
              onClick={() => void save({ is_default: true }, t("work_item_types.typeb.default_set_toast", { name }))}
            />
          )}
          <IconButton
            variant="ghost"
            size="sm"
            icon={<Icon icon={EditOutline} />}
            aria-label={t("common.edit")}
            title={t("common.edit")}
            onClick={() => onEdit(workItemType)}
          />
          {!workItemType.is_default && (
            <IconButton
              variant="ghost"
              size="sm"
              icon={<Icon icon={DeleteOutline} />}
              aria-label={t("common.delete")}
              title={t("common.delete")}
              onClick={() => onDelete(workItemType)}
            />
          )}
        </div>
      }
    />
  );
});
