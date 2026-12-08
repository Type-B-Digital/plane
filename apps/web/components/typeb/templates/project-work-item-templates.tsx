/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: project settings > Templates. See TYPEB_CHANGES.md.

import { useState } from "react";
import { observer } from "mobx-react";
// plane imports
import { Button } from "@makeplane/propel/components/button";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { Menu, MenuContent, MenuItem, MenuTrigger } from "@makeplane/propel/components/menu";
import { DeleteOutline, EditOutline, MoreHorizontalOutline, TemplatesOutline } from "@makeplane/propel/icons";
import { ConfirmDialog } from "@plane/blocks/dialog";
import { EmptyStateCompact } from "@plane/blocks/empty-state";
import { Loader } from "@plane/blocks/skeleton";
import { setToast } from "@plane/blocks/toast";
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import type { TWorkItemTemplate, TWorkItemTemplatePayload } from "@plane/services";
// hooks
import { useUserPermissions } from "@/hooks/store/user";
// local imports
import { WorkItemTemplateFormModal } from "./template-form-modal";
import { templateErrorMessage, useWorkItemTemplates, workItemTemplateService } from "./use-work-item-templates";

type Props = {
  workspaceSlug: string;
  projectId: string;
};

/** The project's work item templates. Project admins add, change and delete them; members see what there is. */
export const ProjectWorkItemTemplates = observer(function ProjectWorkItemTemplates(props: Props) {
  const { workspaceSlug, projectId } = props;
  const { t } = useTranslation();
  const { allowPermissions } = useUserPermissions();
  const canManage = allowPermissions([EUserPermissions.ADMIN], EUserPermissionsLevel.PROJECT, workspaceSlug, projectId);
  const { data: templates, mutate } = useWorkItemTemplates(workspaceSlug, projectId, true);
  // states: the template being edited (null for a new one; undefined when the form is closed)
  const [editing, setEditing] = useState<TWorkItemTemplate | null | undefined>(undefined);
  // The template to delete stays set while the dialog closes, so its name doesn't vanish mid-animation.
  const [deleting, setDeleting] = useState<TWorkItemTemplate | null>(null);
  const [isConfirmOpen, setIsConfirmOpen] = useState(false);
  const [isDeleting, setIsDeleting] = useState(false);

  const save = async (data: TWorkItemTemplatePayload) => {
    const action = editing ? "update" : "create";
    try {
      const saved = editing
        ? await workItemTemplateService.update(workspaceSlug, projectId, editing.id, data)
        : await workItemTemplateService.create(workspaceSlug, projectId, data);
      await mutate();
      setEditing(undefined);
      setToast({ type: "success", title: t(`templates.toasts.${action}.success.title`), message: saved.name });
    } catch (error) {
      setToast({
        type: "error",
        title: t(`templates.toasts.${action}.error.title`),
        message: templateErrorMessage(error) ?? t(`templates.toasts.${action}.error.message`),
      });
    }
  };

  const remove = async () => {
    if (!deleting) return;
    setIsDeleting(true);
    try {
      await workItemTemplateService.remove(workspaceSlug, projectId, deleting.id);
      await mutate();
      setToast({ type: "success", title: t("templates.toasts.delete.success.title"), message: deleting.name });
      setIsConfirmOpen(false);
    } catch (error) {
      setToast({
        type: "error",
        title: t("templates.toasts.delete.error.title"),
        message: templateErrorMessage(error) ?? t("templates.toasts.delete.error.message"),
      });
    } finally {
      setIsDeleting(false);
    }
  };

  return (
    <>
      {editing !== undefined && (
        <WorkItemTemplateFormModal
          workspaceSlug={workspaceSlug}
          projectId={projectId}
          template={editing}
          onClose={() => setEditing(undefined)}
          onSubmit={save}
        />
      )}
      <ConfirmDialog
        isOpen={isConfirmOpen}
        handleClose={() => setIsConfirmOpen(false)}
        handleSubmit={remove}
        isSubmitting={isDeleting}
        primaryButtonText={{ default: t("common.delete"), loading: t("deleting") }}
        title={t("templates.delete_confirmation.title")}
        content={t("templates.settings.work_item.delete_description", { templateName: deleting?.name ?? "" })}
      />
      <div className="flex items-center justify-between gap-3 pb-4">
        {canManage ? (
          <span />
        ) : (
          <p className="text-body-xs-regular text-tertiary">
            {t("templates.settings.create_template.no_permission.project")}
          </p>
        )}
        {canManage && (
          <Button
            variant="primary"
            size="md"
            stretch="auto"
            onClick={() => setEditing(null)}
            label={t("templates.settings.new_work_item_template")}
          />
        )}
      </div>
      {!templates ? (
        <Loader className="space-y-3">
          <Loader.Item height="56px" />
          <Loader.Item height="56px" />
        </Loader>
      ) : templates.length === 0 ? (
        <EmptyStateCompact
          assetKey="template"
          assetClassName="size-20"
          title={t("templates.settings.work_item.empty.title")}
          description={t("templates.settings.work_item.empty.description")}
          actions={
            canManage
              ? [{ label: t("templates.empty_state.no_templates.button"), onClick: () => setEditing(null) }]
              : []
          }
          align="start"
          rootClassName="py-16"
        />
      ) : (
        <ul className="flex flex-col divide-y divide-subtle-1 rounded-md border border-subtle-1 bg-layer-1">
          {templates.map((template) => (
            <li key={template.id} className="flex items-center gap-3 px-4 py-3">
              <Icon icon={<TemplatesOutline className="size-4 shrink-0" />} tint="tertiary" />
              <div className="flex min-w-0 grow flex-col gap-0.5">
                <span className="truncate text-body-sm-medium text-primary">{template.name}</span>
                {template.short_description && (
                  <span className="truncate text-body-xs-regular text-tertiary">{template.short_description}</span>
                )}
              </div>
              {canManage && (
                <Menu>
                  <MenuTrigger
                    render={
                      <IconButton
                        variant="ghost"
                        size="sm"
                        aria-label={t("common.actions.edit")}
                        icon={<Icon icon={MoreHorizontalOutline} />}
                      />
                    }
                  />
                  <MenuContent side="bottom" align="end">
                    <MenuItem
                      icon={<Icon icon={EditOutline} />}
                      label={t("common.actions.edit")}
                      onClick={() => setEditing(template)}
                    />
                    <MenuItem
                      variant="danger"
                      icon={<Icon icon={DeleteOutline} />}
                      label={t("common.actions.delete")}
                      onClick={() => {
                        setDeleting(template);
                        setIsConfirmOpen(true);
                      }}
                    />
                  </MenuContent>
                </Menu>
              )}
            </li>
          ))}
        </ul>
      )}
    </>
  );
});
