/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// plane imports
import { API_BASE_URL } from "@plane/constants";
// api service
import { APIService } from "../api.service";

/** A work log: time someone spent on a work item. duration is minutes; logged_at is the day worked (YYYY-MM-DD). */
export type TWorkLog = {
  id: string;
  duration: number;
  description: string;
  logged_at: string;
  logged_by: string;
  issue_id: string;
  project_id: string;
  workspace_id: string;
  created_at: string;
  updated_at: string;
  created_by: string | null;
  updated_by: string | null;
};

export type TWorkLogPayload = Partial<Pick<TWorkLog, "duration" | "description" | "logged_at">>;

/** Days to cover, YYYY-MM-DD, both inclusive and optional. */
export type TWorkLogDayRange = {
  logged_at__gte?: string;
  logged_at__lte?: string;
};

export type TWorkLogSummary = {
  duration: number;
  entries: number;
  work_items: { issue_id: string; name: string; sequence_id: number; duration: number; entries: number }[];
  members: { member_id: string; duration: number; entries: number }[];
};

export type TWorkLogExportFormat = "csv" | "xlsx" | "json";

export type TWorkLogExport = {
  id: string;
  created_at: string;
  provider: TWorkLogExportFormat;
  status: "queued" | "processing" | "completed" | "failed";
  url: string | null;
  project: string[] | null;
};

const rethrow = (error: { response?: { data?: unknown } }) => {
  throw error?.response?.data;
};

/**
 * Type B's work logs (time tracking) for the web app, at the API's session endpoints (plane/typeb/app/). The same
 * rules as Plane's v1 work log API apply: time tracking must be on for the project, guests can't log time, and only
 * project admins change other people's logs.
 */
export class WorkLogService extends APIService {
  constructor(BASE_URL?: string) {
    super(BASE_URL || API_BASE_URL);
  }

  private workLogsPath(workspaceSlug: string, projectId: string, workItemId: string) {
    return `/api/workspaces/${workspaceSlug}/projects/${projectId}/issues/${workItemId}/worklogs/`;
  }

  async list(workspaceSlug: string, projectId: string, workItemId: string): Promise<TWorkLog[]> {
    return this.get(this.workLogsPath(workspaceSlug, projectId, workItemId))
      .then((response) => response?.data)
      .catch(rethrow);
  }

  async create(workspaceSlug: string, projectId: string, workItemId: string, data: TWorkLogPayload): Promise<TWorkLog> {
    return this.post(this.workLogsPath(workspaceSlug, projectId, workItemId), data)
      .then((response) => response?.data)
      .catch(rethrow);
  }

  async update(
    workspaceSlug: string,
    projectId: string,
    workItemId: string,
    workLogId: string,
    data: TWorkLogPayload
  ): Promise<TWorkLog> {
    return this.patch(`${this.workLogsPath(workspaceSlug, projectId, workItemId)}${workLogId}/`, data)
      .then((response) => response?.data)
      .catch(rethrow);
  }

  async remove(workspaceSlug: string, projectId: string, workItemId: string, workLogId: string): Promise<void> {
    return this.delete(`${this.workLogsPath(workspaceSlug, projectId, workItemId)}${workLogId}/`)
      .then(() => undefined)
      .catch(rethrow);
  }

  /** The project's logged time in all, per work item and per member. */
  async summary(workspaceSlug: string, projectId: string, range: TWorkLogDayRange = {}): Promise<TWorkLogSummary> {
    return this.get(`/api/workspaces/${workspaceSlug}/projects/${projectId}/worklogs/summary/`, { params: range })
      .then((response) => response?.data)
      .catch(rethrow);
  }

  /** The person's recent timesheet exports, newest first. */
  async listExports(workspaceSlug: string): Promise<TWorkLogExport[]> {
    return this.get(`/api/workspaces/${workspaceSlug}/worklogs/exports/`)
      .then((response) => response?.data)
      .catch(rethrow);
  }

  /** Starts a timesheet export of the given projects (all the person's projects with time tracking on by default). */
  async requestExport(
    workspaceSlug: string,
    data: TWorkLogDayRange & { provider?: TWorkLogExportFormat; project?: string[] }
  ): Promise<TWorkLogExport> {
    return this.post(`/api/workspaces/${workspaceSlug}/worklogs/exports/`, data)
      .then((response) => response?.data)
      .catch(rethrow);
  }
}
