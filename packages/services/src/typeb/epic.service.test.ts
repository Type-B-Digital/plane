/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it, vi } from "vitest";
import { EpicService } from "./epic.service";

type TRequests = Record<"get" | "post" | "delete", ReturnType<typeof vi.fn>>;

function stubbed() {
  const service = new EpicService("https://plane.example.com");
  const requests = service as unknown as TRequests;
  for (const method of ["get", "post", "delete"] as const) {
    requests[method] = vi.fn().mockResolvedValue({ data: { method } });
  }
  return { service, requests };
}

const BASE = "/api/workspaces/acme/projects/p1/epics/";

describe("EpicService", () => {
  it("reads an epic's progress", async () => {
    const { service, requests } = stubbed();
    await expect(service.analytics("acme", "p1", "e1")).resolves.toEqual({ method: "get" });
    expect(requests.get).toHaveBeenCalledWith(`${BASE}e1/analytics/`);
  });

  it("turns epics on and off", async () => {
    const { service, requests } = stubbed();
    await service.enable("acme", "p1");
    expect(requests.post).toHaveBeenCalledWith(`${BASE}enable/`);
    await service.disable("acme", "p1");
    expect(requests.delete).toHaveBeenCalledWith(`${BASE}enable/`);
  });

  it("rejects with the API's error body", async () => {
    const { service, requests } = stubbed();
    requests.post.mockRejectedValue({ response: { data: { error: "Forbidden" } } });
    await expect(service.enable("acme", "p1")).rejects.toEqual({ error: "Forbidden" });
  });
});
