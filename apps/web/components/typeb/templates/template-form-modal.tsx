/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: creating and changing a work item template. See TYPEB_CHANGES.md.

import { useRef } from "react";
import { observer } from "mobx-react";
import { Controller, useForm } from "react-hook-form";
// plane imports
import { Button } from "@makeplane/propel/components/button";
import {
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogHeader,
  DialogHeading,
  DialogMain,
  DialogTitle,
} from "@makeplane/propel/components/dialog";
import { InputField } from "@makeplane/propel/components/input-field";
import { TextAreaField } from "@makeplane/propel/components/text-area-field";
import type { EditorRefApi } from "@plane/editor";
import { useTranslation } from "@plane/i18n";
import type { TWorkItemTemplate, TWorkItemTemplatePayload } from "@plane/services";
import type { TIssuePriorities } from "@plane/types";
import { getDescriptionPlaceholderI18n } from "@plane/utils";
// components
import { EstimateSelect } from "@/components/dropdowns/estimate/estimate-select";
import { LabelSelect } from "@/components/dropdowns/label/label-select";
import { MemberSelect } from "@/components/dropdowns/member/member-select";
import { ModuleSelect } from "@/components/dropdowns/module/module-select";
import { PrioritySelect } from "@/components/dropdowns/priority/priority-select";
import { StateSelect } from "@/components/dropdowns/state/state-select";
import { RichTextEditor } from "@/components/editor/rich-text";
// hooks
import { useProjectEstimates } from "@/hooks/store/estimates";
import { useProject } from "@/hooks/store/use-project";
import { useWorkspace } from "@/hooks/store/use-workspace";
// work item types
import { useIsWorkItemTypesEnabled } from "@/components/typeb/work-item-types/hooks";
import { WorkItemTypeSelect } from "@/components/typeb/work-item-types/type-select";
// services
import { WorkspaceService } from "@/services/workspace.service";
// local imports
import { TEMPLATE_NAME_MAX_LENGTH } from "./use-work-item-templates";

const workspaceService = new WorkspaceService();

type TFormValues = {
  name: string;
  short_description: string;
  work_item_name: string;
  description_html: string;
  priority: TIssuePriorities;
  state_id: string | null;
  type_id: string | null;
  assignee_ids: string[];
  label_ids: string[];
  module_ids: string[];
  estimate_point: string | null;
};

const ids = (references: { id: string }[] | undefined) => (references ?? []).map((reference) => reference.id);

function formValues(template: TWorkItemTemplate | null): TFormValues {
  const data = template?.template_data;
  return {
    name: template?.name ?? "",
    short_description: template?.short_description ?? "",
    work_item_name: data?.name ?? "",
    description_html: data?.description_html ?? "",
    priority: data?.priority ?? "none",
    state_id: (data?.state && "id" in data.state && data.state.id) || null,
    type_id: (data?.type && "id" in data.type && data.type.id) || null,
    assignee_ids: ids(data?.assignees),
    label_ids: ids(data?.labels),
    module_ids: ids(data?.modules),
    estimate_point: (data?.estimate_point && "id" in data.estimate_point && data.estimate_point.id) || null,
  };
}

/** The type is sent only when it changed: the API refuses a type that has been deactivated since it was set, and
 * that shouldn't stop other changes to the template. */
function payload(values: TFormValues, initialTypeId: string | null): TWorkItemTemplatePayload {
  return {
    name: values.name.trim(),
    short_description: values.short_description.trim(),
    template_data: {
      name: values.work_item_name,
      description_html: values.description_html,
      priority: values.priority,
      state: values.state_id,
      assignees: values.assignee_ids,
      labels: values.label_ids,
      modules: values.module_ids,
      estimate_point: values.estimate_point,
      ...(values.type_id !== initialTypeId && { type: values.type_id }),
    },
  };
}

type Props = {
  workspaceSlug: string;
  projectId: string;
  /** The template to change, or null to create one. */
  template: TWorkItemTemplate | null;
  onClose: () => void;
  onSubmit: (data: TWorkItemTemplatePayload) => Promise<void>;
};

/**
 * The template's own name and summary, then the work item it starts: title, description and properties, with the
 * same pickers as the create work item form. Images can't be added to a template's description: an image belongs to
 * one work item. Mount it to open it, so the form and editor start from the template each time.
 */
export const WorkItemTemplateFormModal = observer(function WorkItemTemplateFormModal(props: Props) {
  const { workspaceSlug, projectId, template, onClose, onSubmit } = props;
  const { t } = useTranslation();
  const editorRef = useRef<EditorRefApi>(null);
  // store hooks
  const { getWorkspaceBySlug } = useWorkspace();
  const { getProjectById } = useProject();
  const { areEstimateEnabledByProjectId } = useProjectEstimates();
  const typesOn = useIsWorkItemTypesEnabled(projectId);
  // form
  const {
    control,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<TFormValues>({ defaultValues: formValues(template) });
  const initialTypeId = formValues(template).type_id;
  // derived values
  const workspaceId = getWorkspaceBySlug(workspaceSlug)?.id ?? "";
  const project = getProjectById(projectId);
  const nameRules = {
    maxLength: {
      value: TEMPLATE_NAME_MAX_LENGTH,
      message: t("templates.settings.form.work_item.template.name.validation.maxLength"),
    },
  };

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !isSubmitting) onClose();
      }}
    >
      <DialogContent size="lg">
        <form
          onSubmit={handleSubmit((values) => onSubmit(payload(values, initialTypeId)))}
          className="flex min-h-0 flex-1 flex-col"
        >
          <DialogMain>
            <DialogHeader>
              <DialogHeading>
                <DialogTitle>
                  {template
                    ? t("templates.settings.work_item.edit_title")
                    : t("templates.settings.new_work_item_template")}
                </DialogTitle>
              </DialogHeading>
            </DialogHeader>
            <DialogBody tabIndex={0} render={<div className="vertical-scrollbar scrollbar-sm" />}>
              <div className="flex flex-col gap-5">
                <Controller
                  control={control}
                  name="name"
                  rules={{
                    validate: (value) =>
                      value.trim() !== "" || t("templates.settings.form.work_item.template.name.validation.required"),
                    ...nameRules,
                  }}
                  render={({ field: { value, onChange, ref } }) => (
                    <InputField
                      size="lg"
                      orientation="vertical"
                      name="name"
                      id="template-name"
                      label={t("templates.settings.work_item.fields.template_name")}
                      required
                      error={errors.name?.message}
                      value={value}
                      onChange={onChange}
                      ref={ref}
                      placeholder={t("templates.settings.form.work_item.template.name.placeholder")}
                    />
                  )}
                />
                <Controller
                  control={control}
                  name="short_description"
                  render={({ field: { value, onChange } }) => (
                    <TextAreaField
                      size="lg"
                      autoResize
                      maxRows={4}
                      name="short_description"
                      label={t("templates.settings.work_item.fields.template_description")}
                      placeholder={t("templates.settings.form.work_item.template.description.placeholder")}
                      value={value}
                      onChange={onChange}
                    />
                  )}
                />
                <section className="flex flex-col gap-3 border-t border-subtle-1 pt-5">
                  <div className="flex flex-col gap-0.5">
                    <h4 className="text-body-sm-medium text-primary">{t("common.work_item")}</h4>
                    <p className="text-body-xs-regular text-tertiary">
                      {t("templates.settings.work_item.fields.work_item_description")}
                    </p>
                  </div>
                  <Controller
                    control={control}
                    name="work_item_name"
                    rules={{
                      maxLength: {
                        value: TEMPLATE_NAME_MAX_LENGTH,
                        message: t("templates.settings.form.work_item.name.validation.maxLength"),
                      },
                    }}
                    render={({ field: { value, onChange, ref } }) => (
                      <InputField
                        size="lg"
                        orientation="vertical"
                        name="work_item_name"
                        id="template-work-item-name"
                        label={t("common.title")}
                        error={errors.work_item_name?.message}
                        value={value}
                        onChange={onChange}
                        ref={ref}
                        placeholder={t("templates.settings.form.work_item.name.placeholder")}
                      />
                    )}
                  />
                  <div className="rounded-lg border border-subtle-1 bg-layer-2 focus-within:border-accent-strong">
                    <Controller
                      control={control}
                      name="description_html"
                      render={({ field: { value, onChange } }) => (
                        <RichTextEditor
                          editable
                          id="work-item-template-editor"
                          ref={editorRef}
                          initialValue={value || "<p></p>"}
                          workspaceSlug={workspaceSlug}
                          workspaceId={workspaceId}
                          projectId={projectId}
                          disabledExtensions={["image"]}
                          onChange={(_description: object, html: string) => onChange(html)}
                          placeholder={(isFocused, description) =>
                            t(getDescriptionPlaceholderI18n(isFocused, description))
                          }
                          searchMentionCallback={async (search) =>
                            await workspaceService.searchEntity(workspaceSlug, { ...search, project_id: projectId })
                          }
                          uploadFile={async () => {
                            throw new Error(t("templates.settings.work_item.no_images"));
                          }}
                          duplicateFile={async () => {
                            throw new Error(t("templates.settings.work_item.no_images"));
                          }}
                          containerClassName="pt-3"
                          // The editable area fills the box, so clicking anywhere in it starts typing.
                          editorClassName="min-h-[120px]"
                        />
                      )}
                    />
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    {/* The type a work item made from the template gets. With none, the create form keeps its own. */}
                    {typesOn && (
                      <Controller
                        control={control}
                        name="type_id"
                        render={({ field: { value, onChange } }) => (
                          <WorkItemTypeSelect
                            projectId={projectId}
                            value={value}
                            onChange={onChange}
                            clearOption={{ label: t("common.none"), onSelect: () => onChange(null) }}
                            variant="pill-md"
                          />
                        )}
                      />
                    )}
                    <Controller
                      control={control}
                      name="state_id"
                      render={({ field: { value, onChange } }) => (
                        <StateSelect projectId={projectId} value={value} onChange={onChange} variant="pill-md" />
                      )}
                    />
                    <Controller
                      control={control}
                      name="priority"
                      render={({ field: { value, onChange } }) => (
                        <PrioritySelect value={value} onChange={onChange} variant="pill-md" />
                      )}
                    />
                    <Controller
                      control={control}
                      name="assignee_ids"
                      render={({ field: { value, onChange } }) => (
                        <MemberSelect
                          projectId={projectId}
                          value={value}
                          onChange={onChange}
                          placeholder={t("assignees")}
                          multiple
                          variant={value?.length ? "avatar-group-md" : "pill-md"}
                        />
                      )}
                    />
                    <Controller
                      control={control}
                      name="label_ids"
                      render={({ field: { value, onChange } }) => (
                        <LabelSelect
                          projectId={projectId}
                          value={value}
                          onChange={onChange}
                          variant="pill-md"
                          placeholder={t("labels")}
                        />
                      )}
                    />
                    {project?.module_view && (
                      <Controller
                        control={control}
                        name="module_ids"
                        render={({ field: { value, onChange } }) => (
                          <ModuleSelect
                            multiple
                            projectId={projectId}
                            value={value}
                            onChange={onChange}
                            placeholder={t("modules")}
                            variant="pill-md"
                          />
                        )}
                      />
                    )}
                    {areEstimateEnabledByProjectId(projectId) && (
                      <Controller
                        control={control}
                        name="estimate_point"
                        render={({ field: { value, onChange } }) => (
                          <EstimateSelect
                            value={value || undefined}
                            onChange={onChange}
                            projectId={projectId}
                            variant="pill-md"
                            placeholder={t("estimate")}
                          />
                        )}
                      />
                    )}
                  </div>
                </section>
              </div>
            </DialogBody>
          </DialogMain>
          <DialogActions>
            <Button
              variant="secondary"
              size="md"
              stretch="auto"
              onClick={onClose}
              disabled={isSubmitting}
              label={t("common.cancel")}
            />
            <Button
              variant="primary"
              size="md"
              stretch="auto"
              type="submit"
              loading={isSubmitting}
              label={
                template
                  ? t("templates.settings.form.work_item.button.update")
                  : t("templates.settings.form.work_item.button.create")
              }
            />
          </DialogActions>
        </form>
      </DialogContent>
    </Dialog>
  );
});
