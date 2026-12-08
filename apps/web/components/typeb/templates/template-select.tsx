/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: picking a work item template in the create work item form. See TYPEB_CHANGES.md.

import { observer } from "mobx-react";
import { useFormContext, useWatch } from "react-hook-form";
// plane imports
import { Icon } from "@makeplane/propel/components/icon";
import {
  Menu,
  MenuContent,
  MenuItem,
  MenuLinkItem,
  MenuSeparator,
  MenuTrigger,
} from "@makeplane/propel/components/menu";
import { Pill as PillChrome } from "@makeplane/propel/elements/pill";
import { AddOutline, TemplatesOutline } from "@makeplane/propel/icons";
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import type { TIssue } from "@plane/types";
// hooks
import { useIssueModal } from "@/hooks/context/use-issue-modal";
import { useUserPermissions } from "@/hooks/store/user";
// local imports
import { isEpicType } from "../epics/hooks";
import { useWorkItemTemplates } from "./use-work-item-templates";

type Props = {
  workspaceSlug: string;
  projectId: string | null;
  disabled?: boolean;
};

/**
 * The project's templates, next to the project in the form's header. Picking one fills the form from it (the modal's
 * handleTemplateChange). Shown to project admins and members; admins also get a link to add one. Not shown when
 * creating an epic: these are work item templates, and a template's type would turn the epic into a work item.
 */
export const WorkItemTemplateSelect = observer(function WorkItemTemplateSelect(props: Props) {
  const { workspaceSlug, projectId, disabled = false } = props;
  const { t } = useTranslation();
  const { allowPermissions } = useUserPermissions();
  const { workItemTemplateId, setWorkItemTemplateId, isApplyingTemplate } = useIssueModal();
  const { control } = useFormContext<TIssue>();
  const isEpic = isEpicType(useWatch({ control, name: "type_id" }));
  // derived values
  const level = EUserPermissionsLevel.PROJECT;
  const projectArgs = [level, workspaceSlug, projectId ?? undefined] as const;
  const canUse = !!projectId && allowPermissions([EUserPermissions.ADMIN, EUserPermissions.MEMBER], ...projectArgs);
  const canManage = !!projectId && allowPermissions([EUserPermissions.ADMIN], ...projectArgs);
  const { data: templates } = useWorkItemTemplates(workspaceSlug, projectId, canUse);
  const selected = templates?.find((template) => template.id === workItemTemplateId);

  if (isEpic || !canUse || (!templates?.length && !canManage)) return null;

  return (
    <Menu>
      <MenuTrigger
        disabled={disabled || isApplyingTemplate}
        aria-label={t("templates.dropdown.tooltip.work_item")}
        render={
          <PillChrome size="sm" variant="outline">
            <Icon icon={<TemplatesOutline className="size-3.5" />} />
            <span className="max-w-40 truncate">
              {isApplyingTemplate
                ? t("templates.settings.use_template.button.loading")
                : (selected?.name ?? t("common.templates"))}
            </span>
          </PillChrome>
        }
      />
      <MenuContent side="bottom" align="start">
        {templates?.length ? (
          templates.map((template) => (
            <MenuItem
              key={template.id}
              label={template.name}
              description={template.short_description || undefined}
              selected={template.id === workItemTemplateId}
              onClick={() => {
                if (template.id !== workItemTemplateId) setWorkItemTemplateId(template.id);
              }}
            />
          ))
        ) : (
          <MenuItem label={t("templates.dropdown.no_results.work_item")} disabled />
        )}
        {canManage && (
          <>
            <MenuSeparator />
            <MenuLinkItem
              icon={<Icon icon={AddOutline} tint="secondary" />}
              label={t("templates.dropdown.add.work_item")}
              href={`/${workspaceSlug}/settings/projects/${projectId}/templates`}
              target="_blank"
              rel="noreferrer noopener"
            />
          </>
        )}
      </MenuContent>
    </Menu>
  );
});
