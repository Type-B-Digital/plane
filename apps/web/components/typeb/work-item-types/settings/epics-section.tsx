/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: epics (see TYPEB_CHANGES.md). Turning epics on or off for a project, and the epic type's icon and
// description. Epics don't need work item types to be on.

import { useState } from "react";
import { observer } from "mobx-react";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { Switch } from "@makeplane/propel/components/switch";
import { EditOutline } from "@makeplane/propel/icons";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import { EpicService, workItemTypeErrorMessage } from "@plane/services";
// components
import { SettingsBoxedControlItem } from "@/components/settings/boxed-control-item";
import { SettingsHeading } from "@/components/settings/heading";
// local imports
import { getEpicType } from "../../epics/hooks";
import { workItemTypeStore } from "../store";
import { WorkItemTypeLogo } from "../type-icon";
import { WorkItemTypeFormModal } from "./type-form-modal";

const epicService = new EpicService();

type Props = {
  workspaceSlug: string;
  projectId: string;
};

export const EpicsSettingsSection = observer(function EpicsSettingsSection(props: Props) {
  const { workspaceSlug, projectId } = props;
  const { t } = useTranslation();
  const [isSaving, setIsSaving] = useState(false);
  const [isEditing, setIsEditing] = useState(false);
  const epicType = getEpicType(projectId);
  const epicsOn = Boolean(epicType?.is_active);

  const toggle = async (on: boolean) => {
    setIsSaving(true);
    try {
      if (on) await epicService.enable(workspaceSlug, projectId);
      else await epicService.disable(workspaceSlug, projectId);
      await workItemTypeStore.fetchProjectTypes(workspaceSlug, projectId, true);
      setToast({
        type: "success",
        title: t("common.success"),
        message: t(on ? "epic.typeb.settings.on_toast" : "epic.typeb.settings.off_toast"),
      });
    } catch (error) {
      setToast({
        type: "error",
        title: t("common.error.label"),
        message: workItemTypeErrorMessage(error) ?? t("common.error.message"),
      });
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <section className="mt-12 flex flex-col gap-y-4">
      <SettingsHeading title={t("common.epics")} description={t("epic.typeb.settings.description")} variant="h6" />
      <SettingsBoxedControlItem
        icon={<WorkItemTypeLogo logo={epicType?.logo_props ?? epicLogo} size={24} />}
        title={t("epic.typeb.settings.toggle_title")}
        description={epicType?.description || t("epic.typeb.settings.toggle_description")}
        control={
          <div className="flex items-center gap-1">
            <Switch
              size="sm"
              checked={epicsOn}
              disabled={isSaving}
              aria-label={t("epic.typeb.settings.toggle_title")}
              onCheckedChange={(checked) => void toggle(checked)}
            />
            {epicType && (
              <IconButton
                variant="ghost"
                size="sm"
                icon={<Icon icon={EditOutline} />}
                aria-label={t("common.edit")}
                title={t("common.edit")}
                onClick={() => setIsEditing(true)}
              />
            )}
          </div>
        }
      />
      <WorkItemTypeFormModal
        workspaceSlug={workspaceSlug}
        projectId={projectId}
        isOpen={isEditing}
        workItemType={epicType}
        onClose={() => setIsEditing(false)}
      />
    </section>
  );
});

// The epic type's look before epics are first turned on.
const epicLogo = { in_use: "icon" as const, icon: { name: "Epic", color: "#ffffff", background_color: "#7c3aed" } };
