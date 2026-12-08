/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// plane imports
import { API_BASE_URL, DEFAULT_WORK_ITEM_FORM_VALUES } from "@plane/constants";
import type { TIssue, TIssuePriorities } from "@plane/types";
// api service
import { APIService } from "../api.service";

/** A reference a template makes, as the API returns it: the id, plus a name to show where it has one. */
export type TWorkItemTemplateReference = { id: string; name?: string; display_name?: string; value?: string };

/** What a work item made from the template starts with, in the shape of Plane's template_data. References the
 * project no longer has (a deleted label, a member who left) are left out by the API. */
export type TWorkItemTemplateData = {
  name: string;
  description_html: string;
  priority: TIssuePriorities;
  state: TWorkItemTemplateReference | Record<string, never>;
  type: TWorkItemTemplateReference | Record<string, never>;
  estimate_point: TWorkItemTemplateReference | Record<string, never>;
  assignees: TWorkItemTemplateReference[];
  labels: TWorkItemTemplateReference[];
  modules: TWorkItemTemplateReference[];
  properties: unknown[];
};

export type TWorkItemTemplate = {
  id: string;
  name: string;
  short_description: string;
  template_type: "workitem";
  template_data: TWorkItemTemplateData;
  project: string;
  workspace: string;
  created_by: string | null;
  updated_by: string | null;
  created_at: string;
  updated_at: string;
};

/** What a write sends: references as ids. A change to template_data replaces the keys sent and keeps the rest. */
export type TWorkItemTemplatePayload = {
  name?: string;
  short_description?: string;
  template_data?: Partial<{
    name: string;
    description_html: string;
    priority: TIssuePriorities;
    state: string | null;
    type: string | null;
    estimate_point: string | null;
    assignees: string[];
    labels: string[];
    modules: string[];
  }>;
};

const referenceId = (reference: { id?: string } | undefined) => reference?.id || null;

/** The create work item form's values for a template: what it sets, and the defaults for the rest. */
export function workItemTemplateFormValues(template: TWorkItemTemplate): Partial<TIssue> {
  const data = template.template_data;
  return {
    project_id: template.project,
    name: data.name ?? "",
    description_html: data.description_html || "<p></p>",
    priority: data.priority ?? "none",
    state_id: referenceId(data.state) ?? "",
    type_id: referenceId(data.type),
    estimate_point: referenceId(data.estimate_point),
    assignee_ids: (data.assignees ?? []).map((assignee) => assignee.id),
    label_ids: (data.labels ?? []).map((label) => label.id),
    module_ids: data.modules?.length ? data.modules.map((module) => module.id) : null,
  };
}

const isSet = (value: unknown) =>
  !(value === null || value === undefined || value === "" || value === "none" || value === "<p></p>") &&
  !(Array.isArray(value) && value.length === 0);

/** What the form was opened with that means the same in any project, as the form keeps when its project changes. */
const PROJECT_FREE_FIELDS = ["name", "description_html", "priority", "start_date", "target_date"] as const;

/**
 * The create work item form after picking a template: the form starts over from what it was opened with (`preload`,
 * such as the cycle or board column it was opened from), and the template's values replace it where the template sets
 * them. Modules add up, so a work item made on a module's page stays in that module.
 *
 * `preload`'s state, cycle, modules, parent, labels and so on belong to the project the form was opened in
 * (`openedInProjectId`). For a template of another project (the person changed the form's project), only its
 * project-free fields apply.
 */
export function applyWorkItemTemplate(
  preload: Partial<TIssue>,
  template: TWorkItemTemplate,
  openedInProjectId: string | null | undefined = preload.project_id
): Partial<TIssue> {
  if (openedInProjectId !== template.project) {
    preload = Object.fromEntries(
      PROJECT_FREE_FIELDS.filter((key) => key in preload).map((key) => [key, preload[key]])
    ) as Partial<TIssue>;
  }
  const values = workItemTemplateFormValues(template);
  const applied: Partial<TIssue> = { ...DEFAULT_WORK_ITEM_FORM_VALUES, ...preload, project_id: template.project };
  for (const [key, value] of Object.entries(values) as [keyof TIssue, unknown][]) {
    if (isSet(value)) (applied as Record<string, unknown>)[key] = value;
  }
  const modules = [...new Set([...(preload.module_ids ?? []), ...(values.module_ids ?? [])])];
  applied.module_ids = modules.length ? modules : null;
  applied.description_html = isSet(values.description_html)
    ? values.description_html
    : preload.description_html || "<p></p>";
  return applied;
}

const rethrow = (error: { response?: { data?: unknown } }) => {
  throw error?.response?.data;
};

/**
 * Type B's work item templates for the web app, at the API's session endpoints (plane/typeb/app/). Project admins
 * manage a project's templates; admins and members list them to use in the create work item form.
 */
export class WorkItemTemplateService extends APIService {
  constructor(BASE_URL?: string) {
    super(BASE_URL || API_BASE_URL);
  }

  private path(workspaceSlug: string, projectId: string) {
    return `/api/workspaces/${workspaceSlug}/projects/${projectId}/work-item-templates/`;
  }

  async list(workspaceSlug: string, projectId: string): Promise<TWorkItemTemplate[]> {
    return this.get(this.path(workspaceSlug, projectId))
      .then((response) => response?.data)
      .catch(rethrow);
  }

  /** A template by its id alone, in any project the person may use templates in. */
  async retrieveById(workspaceSlug: string, templateId: string): Promise<TWorkItemTemplate> {
    return this.get(`/api/workspaces/${workspaceSlug}/work-item-templates/${templateId}/`)
      .then((response) => response?.data)
      .catch(rethrow);
  }

  async retrieve(workspaceSlug: string, projectId: string, templateId: string): Promise<TWorkItemTemplate> {
    return this.get(`${this.path(workspaceSlug, projectId)}${templateId}/`)
      .then((response) => response?.data)
      .catch(rethrow);
  }

  async create(workspaceSlug: string, projectId: string, data: TWorkItemTemplatePayload): Promise<TWorkItemTemplate> {
    return this.post(this.path(workspaceSlug, projectId), data)
      .then((response) => response?.data)
      .catch(rethrow);
  }

  async update(
    workspaceSlug: string,
    projectId: string,
    templateId: string,
    data: TWorkItemTemplatePayload
  ): Promise<TWorkItemTemplate> {
    return this.patch(`${this.path(workspaceSlug, projectId)}${templateId}/`, data)
      .then((response) => response?.data)
      .catch(rethrow);
  }

  async remove(workspaceSlug: string, projectId: string, templateId: string): Promise<void> {
    return this.delete(`${this.path(workspaceSlug, projectId)}${templateId}/`)
      .then(() => undefined)
      .catch(rethrow);
  }
}
