/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: work item types (see TYPEB_CHANGES.md). Project settings > Work item types: turning types on, then making,
// changing and deleting the project's types. Project admins only.

import { useEffect, useState } from "react";
import { observer } from "mobx-react";
import { Button } from "@makeplane/propel/components/button";
import { ConfirmDialog } from "@plane/blocks/dialog";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import type { TWorkItemType } from "@plane/services";
import { workItemTypeErrorMessage } from "@plane/services";
// components
import { SettingsHeading } from "@/components/settings/heading";
// hooks
import { useProject } from "@/hooks/store/use-project";
// local imports
import { workItemTypeStore } from "../store";
import { WorkItemTypeLogo } from "../type-icon";
import { EpicsSettingsSection } from "./epics-section";
import { WorkItemTypeFormModal } from "./type-form-modal";
import { WorkItemTypeRow } from "./type-row";

type Props = {
  workspaceSlug: string;
  projectId: string;
};

export const WorkItemTypesSettingsRoot = observer(function WorkItemTypesSettingsRoot(props: Props) {
  const { workspaceSlug, projectId } = props;
  const { t } = useTranslation();
  const { getProjectById, fetchProjectDetails } = useProject();
  const [isEnableConfirmOpen, setIsEnableConfirmOpen] = useState(false);
  const [isEnabling, setIsEnabling] = useState(false);
  const [formType, setFormType] = useState<TWorkItemType | undefined>();
  const [isFormOpen, setIsFormOpen] = useState(false);
  const [typeToDelete, setTypeToDelete] = useState<TWorkItemType | undefined>();
  const [isDeleting, setIsDeleting] = useState(false);

  const typesOn = Boolean(getProjectById(projectId)?.is_issue_type_enabled);
  // Epics have a settings page of their own.
  const types = workItemTypeStore.getProjectTypes(projectId).filter((type) => !type.is_epic);

  useEffect(() => {
    void workItemTypeStore.fetchProjectTypes(workspaceSlug, projectId, true);
  }, [typesOn, workspaceSlug, projectId]);

  const enableTypes = async () => {
    setIsEnabling(true);
    try {
      await workItemTypeStore.enable(workspaceSlug, projectId);
      await fetchProjectDetails(workspaceSlug, projectId);
      setToast({ type: "success", title: t("common.success"), message: t("work_item_types.typeb.enabled_toast") });
      setIsEnableConfirmOpen(false);
    } catch (error) {
      setToast({
        type: "error",
        title: t("common.error.label"),
        message: workItemTypeErrorMessage(error) ?? t("common.error.message"),
      });
    } finally {
      setIsEnabling(false);
    }
  };

  const deleteType = async () => {
    if (!typeToDelete) return;
    setIsDeleting(true);
    try {
      await workItemTypeStore.remove(workspaceSlug, projectId, typeToDelete.id);
      setToast({
        type: "success",
        title: t("work_item_types.settings.item_delete_confirmation.toast.success.title"),
        message: t("work_item_types.settings.item_delete_confirmation.toast.success.message"),
      });
      setTypeToDelete(undefined);
    } catch (error) {
      setToast({
        type: "error",
        title: t("work_item_types.settings.item_delete_confirmation.toast.error.title"),
        message:
          workItemTypeErrorMessage(error) ?? t("work_item_types.settings.item_delete_confirmation.toast.error.message"),
      });
    } finally {
      setIsDeleting(false);
    }
  };

  return (
    <section className="w-full">
      <SettingsHeading title={t("work_item_types.label")} description={t("work_item_types.typeb.description")} />
      {!typesOn ? (
        <div className="mt-7 flex flex-col items-center gap-4 rounded-lg border border-subtle bg-surface-1 px-6 py-10 text-center">
          <WorkItemTypeLogo
            logo={{ in_use: "icon", icon: { name: "Layers", color: "#ffffff", background_color: "#2563eb" } }}
            size={40}
          />
          <div className="flex max-w-md flex-col gap-1.5">
            <h4 className="text-body-md-medium text-primary">{t("work_item_types.empty_state.enable.title")}</h4>
            <p className="text-body-xs-regular text-tertiary">{t("work_item_types.typeb.enable_description")}</p>
          </div>
          <Button
            variant="primary"
            size="md"
            stretch="auto"
            label={t("work_item_types.empty_state.enable.primary_button.text")}
            onClick={() => setIsEnableConfirmOpen(true)}
          />
        </div>
      ) : (
        <div className="mt-7 flex flex-col gap-y-4">
          <div className="flex items-center justify-between gap-4">
            <SettingsHeading title={t("work_item_types.settings.types.title")} variant="h6" />
            <Button
              variant="secondary"
              size="sm"
              stretch="auto"
              label={t("work_item_types.create.button")}
              onClick={() => {
                setFormType(undefined);
                setIsFormOpen(true);
              }}
            />
          </div>
          <div className="flex flex-col gap-2">
            {types.map((type) => (
              <WorkItemTypeRow
                key={type.id}
                workspaceSlug={workspaceSlug}
                projectId={projectId}
                workItemType={type}
                onEdit={(workItemType) => {
                  setFormType(workItemType);
                  setIsFormOpen(true);
                }}
                onDelete={setTypeToDelete}
              />
            ))}
          </div>
          <p className="text-caption-md-regular text-tertiary">{t("work_item_types.typeb.rules")}</p>
        </div>
      )}
      <EpicsSettingsSection workspaceSlug={workspaceSlug} projectId={projectId} />
      <ConfirmDialog
        isOpen={isEnableConfirmOpen}
        handleClose={() => setIsEnableConfirmOpen(false)}
        handleSubmit={() => void enableTypes()}
        isSubmitting={isEnabling}
        variant="primary"
        title={t("work_item_types.empty_state.enable.confirmation.title")}
        content={t("work_item_types.typeb.enable_confirmation")}
        primaryButtonText={{
          default: t("work_item_types.empty_state.enable.confirmation.button.default"),
          loading: t("work_item_types.empty_state.enable.confirmation.button.loading"),
        }}
      />
      <ConfirmDialog
        isOpen={Boolean(typeToDelete)}
        handleClose={() => setTypeToDelete(undefined)}
        handleSubmit={() => void deleteType()}
        isSubmitting={isDeleting}
        title={t("work_item_types.settings.item_delete_confirmation.title")}
        content={t("work_item_types.typeb.delete_confirmation", { name: typeToDelete?.name ?? "" })}
      />
      <WorkItemTypeFormModal
        workspaceSlug={workspaceSlug}
        projectId={projectId}
        isOpen={isFormOpen}
        workItemType={formType}
        onClose={() => setIsFormOpen(false)}
      />
    </section>
  );
});
