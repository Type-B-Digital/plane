/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// plane imports
import { API_BASE_URL } from "@plane/constants";
import type { TEpicAnalytics } from "@plane/types";
// api service
import { APIService } from "../api.service";
// local imports
import type { TWorkItemType } from "./work-item-type.service";

const rethrow = (error: { response?: { data?: unknown } }) => {
  throw error?.response?.data;
};

/**
 * Type B's epic endpoints for the web app (plane/typeb/app/epics.py) that the web app's own epic services don't
 * cover: turning epics on or off for a project, and an epic's progress.
 */
export class EpicService extends APIService {
  constructor(BASE_URL?: string) {
    super(BASE_URL || API_BASE_URL);
  }

  private projectUrl(workspaceSlug: string, projectId: string) {
    return `/api/workspaces/${workspaceSlug}/projects/${projectId}/epics/`;
  }

  /** The epic's work items by state group, and the overdue ones. */
  async analytics(workspaceSlug: string, projectId: string, epicId: string): Promise<TEpicAnalytics> {
    return this.get(`${this.projectUrl(workspaceSlug, projectId)}${epicId}/analytics/`)
      .then((response) => response?.data)
      .catch(rethrow);
  }

  /** Turns epics on; answers with the project's epic type. */
  async enable(workspaceSlug: string, projectId: string): Promise<TWorkItemType> {
    return this.post(`${this.projectUrl(workspaceSlug, projectId)}enable/`)
      .then((response) => response?.data)
      .catch(rethrow);
  }

  /** Turns epics off; the project's epics keep their type. Answers with the (now inactive) epic type. */
  async disable(workspaceSlug: string, projectId: string): Promise<TWorkItemType | null> {
    return this.delete(`${this.projectUrl(workspaceSlug, projectId)}enable/`)
      .then((response) => response?.data)
      .catch(rethrow);
  }
}
