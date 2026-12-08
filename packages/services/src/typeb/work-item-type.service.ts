/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// plane imports
import { API_BASE_URL } from "@plane/constants";
import type { TLogoProps } from "@plane/types";
// api service
import { APIService } from "../api.service";

/**
 * A work item type, in the shape of Plane's v1 API. Types are kept per project: project_ids holds the one project a
 * type belongs to. One type per project is the default; is_epic types are epics.
 */
export type TWorkItemType = {
  id: string;
  name: string;
  description: string;
  logo_props: TLogoProps | Record<string, never>;
  is_epic: boolean;
  is_default: boolean;
  is_active: boolean;
  level: number;
  project_ids: string[];
  workspace: string;
  external_source: string | null;
  external_id: string | null;
  created_at: string;
  updated_at: string;
  deleted_at: string | null;
  created_by: string | null;
  updated_by: string | null;
};

export type TWorkItemTypePayload = Partial<
  Pick<TWorkItemType, "name" | "description" | "logo_props" | "is_active" | "is_default">
>;

const rethrow = (error: { response?: { data?: unknown } }) => {
  throw error?.response?.data;
};

/**
 * Type B's work item types for the web app, at the API's session endpoints (plane/typeb/app/). The rules are those
 * of the v1 API: project members read a project's types, project admins change them, and types can't be turned off
 * once a project has them on.
 */
export class WorkItemTypeService extends APIService {
  constructor(BASE_URL?: string) {
    super(BASE_URL || API_BASE_URL);
  }

  private projectUrl(workspaceSlug: string, projectId: string) {
    return `/api/workspaces/${workspaceSlug}/projects/${projectId}/work-item-types/`;
  }

  /** Every type of every project the user is in. */
  async listForWorkspace(workspaceSlug: string): Promise<TWorkItemType[]> {
    return this.get(`/api/workspaces/${workspaceSlug}/work-item-types/`)
      .then((response) => response?.data)
      .catch(rethrow);
  }

  async list(workspaceSlug: string, projectId: string): Promise<TWorkItemType[]> {
    return this.get(this.projectUrl(workspaceSlug, projectId))
      .then((response) => response?.data)
      .catch(rethrow);
  }

  /** Turns types on for the project; answers with the project's types (its new default one). */
  async enable(workspaceSlug: string, projectId: string): Promise<TWorkItemType[]> {
    return this.post(`${this.projectUrl(workspaceSlug, projectId)}enable/`)
      .then((response) => response?.data)
      .catch(rethrow);
  }

  async create(workspaceSlug: string, projectId: string, data: TWorkItemTypePayload): Promise<TWorkItemType> {
    return this.post(this.projectUrl(workspaceSlug, projectId), data)
      .then((response) => response?.data)
      .catch(rethrow);
  }

  async update(
    workspaceSlug: string,
    projectId: string,
    typeId: string,
    data: TWorkItemTypePayload
  ): Promise<TWorkItemType> {
    return this.patch(`${this.projectUrl(workspaceSlug, projectId)}${typeId}/`, data)
      .then((response) => response?.data)
      .catch(rethrow);
  }

  async remove(workspaceSlug: string, projectId: string, typeId: string): Promise<void> {
    return this.delete(`${this.projectUrl(workspaceSlug, projectId)}${typeId}/`)
      .then(() => undefined)
      .catch(rethrow);
  }
}
