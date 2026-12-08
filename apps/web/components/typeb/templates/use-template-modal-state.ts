/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: work item templates in the create work item form. See TYPEB_CHANGES.md.

import { useState } from "react";
import { useParams } from "next/navigation";
// plane imports
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import { applyWorkItemTemplate } from "@plane/services";
import type { TIssue } from "@plane/types";
// components
import type { THandleTemplateChangeProps } from "@/components/issues/issue-modal/context";
// local imports
import { templateErrorMessage, workItemTemplateService } from "./use-work-item-templates";

/**
 * The template part of the create work item form's context (IssueModalProvider): which template is picked, and
 * applying it. Applying fetches the template, so it's current, and starts the form over from it and from what the form
 * was opened with (dataForPreload). The API has already left out references that no longer exist.
 */
export function useWorkItemTemplateModalState(templateId: string | undefined, dataForPreload: Partial<TIssue> = {}) {
  const { t } = useTranslation();
  // The project the form was opened in: its own data's, else the page's (as the modal picks it).
  const { projectId: routeProjectId } = useParams();
  const openedInProjectId = dataForPreload.project_id ?? routeProjectId?.toString();
  const [workItemTemplateId, setWorkItemTemplateId] = useState<string | null>(templateId ?? null);
  const [isApplyingTemplate, setIsApplyingTemplate] = useState(false);

  const handleTemplateChange = async ({ workspaceSlug, reset, editorRef }: THandleTemplateChangeProps) => {
    if (!workItemTemplateId) return;
    setIsApplyingTemplate(true);
    try {
      const template = await workItemTemplateService.retrieveById(workspaceSlug, workItemTemplateId);
      const values = applyWorkItemTemplate(dataForPreload, template, openedInProjectId);
      // A template without a type keeps the type the form already has (the project's default, where it has types).
      reset((current) => ({ ...current, ...values, type_id: values.type_id ?? current.type_id ?? null }));
      editorRef.current?.setEditorValue(values.description_html ?? "<p></p>");
    } catch (error) {
      setWorkItemTemplateId(null);
      setToast({
        type: "error",
        title: t("templates.toasts.apply.error.title"),
        message: templateErrorMessage(error) ?? t("templates.toasts.apply.error.message"),
      });
    } finally {
      setIsApplyingTemplate(false);
    }
  };

  return { workItemTemplateId, setWorkItemTemplateId, isApplyingTemplate, setIsApplyingTemplate, handleTemplateChange };
}
