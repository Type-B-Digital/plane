/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import { WorkLogService } from "./worklog.service";

type TRequests = Record<"get" | "post" | "patch" | "delete", ReturnType<typeof vi.fn>>;

/** The service with its HTTP methods replaced, so each test sees the paths and bodies it sends. */
function stubbed() {
  const service = new WorkLogService("https://plane.example.com");
  const requests = service as unknown as TRequests;
  for (const method of ["get", "post", "patch", "delete"] as const) {
    requests[method] = vi.fn().mockResolvedValue({ data: { method } });
  }
  return { service, requests };
}

const BASE = "/api/workspaces/acme/projects/p1/issues/w1/worklogs/";

describe("WorkLogService", () => {
  let service: WorkLogService;
  let requests: TRequests;

  beforeEach(() => {
    ({ service, requests } = stubbed());
  });

  it("lists, creates, updates and deletes a work item's logs at the app's endpoints", async () => {
    await expect(service.list("acme", "p1", "w1")).resolves.toEqual({ method: "get" });
    expect(requests.get).toHaveBeenCalledWith(BASE);

    await service.create("acme", "p1", "w1", { duration: 90, description: "Spec" });
    expect(requests.post).toHaveBeenCalledWith(BASE, { duration: 90, description: "Spec" });

    await service.update("acme", "p1", "w1", "l1", { duration: 30 });
    expect(requests.patch).toHaveBeenCalledWith(`${BASE}l1/`, { duration: 30 });

    await expect(service.remove("acme", "p1", "w1", "l1")).resolves.toBeUndefined();
    expect(requests.delete).toHaveBeenCalledWith(`${BASE}l1/`);
  });

  it("asks for a project's summary for a range of days", async () => {
    await service.summary("acme", "p1", { logged_at__gte: "2026-12-01" });

    expect(requests.get).toHaveBeenCalledWith("/api/workspaces/acme/projects/p1/worklogs/summary/", {
      params: { logged_at__gte: "2026-12-01" },
    });
  });

  it("lists and requests timesheet exports", async () => {
    await service.listExports("acme");
    await service.requestExport("acme", { provider: "csv", project: ["p1"] });

    expect(requests.get).toHaveBeenCalledWith("/api/workspaces/acme/worklogs/exports/");
    expect(requests.post).toHaveBeenCalledWith("/api/workspaces/acme/worklogs/exports/", {
      provider: "csv",
      project: ["p1"],
    });
  });

  it("rejects with the API's error body", async () => {
    requests.post.mockRejectedValue({ response: { data: { error: "Time tracking is not enabled" } } });

    await expect(service.create("acme", "p1", "w1", { duration: 5 })).rejects.toEqual({
      error: "Time tracking is not enabled",
    });
  });
});
