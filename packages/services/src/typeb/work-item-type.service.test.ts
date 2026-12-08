/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import type { TWorkItemType } from "./work-item-type.service";
import { WorkItemTypeService } from "./work-item-type.service";
import {
  defaultWorkItemType,
  projectWorkItemTypes,
  selectableWorkItemTypes,
  workItemTypeErrorMessage,
} from "./work-item-types";

type TRequests = Record<"get" | "post" | "patch" | "delete", ReturnType<typeof vi.fn>>;

function stubbed() {
  const service = new WorkItemTypeService("https://plane.example.com");
  const requests = service as unknown as TRequests;
  for (const method of ["get", "post", "patch", "delete"] as const) {
    requests[method] = vi.fn().mockResolvedValue({ data: { method } });
  }
  return { service, requests };
}

const BASE = "/api/workspaces/acme/projects/p1/work-item-types/";

function workItemType(id: string, fields: Partial<TWorkItemType> = {}): TWorkItemType {
  return {
    id,
    name: id,
    description: "",
    logo_props: {},
    is_epic: false,
    is_default: false,
    is_active: true,
    level: 0,
    project_ids: ["p1"],
    workspace: "w",
    external_source: null,
    external_id: null,
    created_at: "",
    updated_at: "",
    deleted_at: null,
    created_by: null,
    updated_by: null,
    ...fields,
  };
}

describe("WorkItemTypeService", () => {
  let service: WorkItemTypeService;
  let requests: TRequests;

  beforeEach(() => {
    ({ service, requests } = stubbed());
  });

  it("calls the app's endpoints for a project's types", async () => {
    await expect(service.list("acme", "p1")).resolves.toEqual({ method: "get" });
    expect(requests.get).toHaveBeenCalledWith(BASE);

    await service.enable("acme", "p1");
    expect(requests.post).toHaveBeenCalledWith(`${BASE}enable/`);

    await service.create("acme", "p1", { name: "Bug" });
    expect(requests.post).toHaveBeenCalledWith(BASE, { name: "Bug" });

    await service.update("acme", "p1", "t1", { is_default: true });
    expect(requests.patch).toHaveBeenCalledWith(`${BASE}t1/`, { is_default: true });

    await expect(service.remove("acme", "p1", "t1")).resolves.toBeUndefined();
    expect(requests.delete).toHaveBeenCalledWith(`${BASE}t1/`);
  });

  it("lists the types of the user's projects", async () => {
    await service.listForWorkspace("acme");
    expect(requests.get).toHaveBeenCalledWith("/api/workspaces/acme/work-item-types/");
  });

  it("rejects with the API's error body", async () => {
    requests.delete.mockRejectedValue({ response: { data: { error: "Work items still have this type" } } });
    await expect(service.remove("acme", "p1", "t1")).rejects.toEqual({ error: "Work items still have this type" });
  });
});

describe("work item type helpers", () => {
  const types = [
    workItemType("default", { is_default: true }),
    workItemType("bug"),
    workItemType("old", { is_active: false }),
    workItemType("epic", { is_epic: true }),
    workItemType("elsewhere", { project_ids: ["p2"], is_default: true }),
  ];

  it("picks a project's types and its default", () => {
    expect(projectWorkItemTypes(types, "p1").map((type) => type.id)).toEqual(["default", "bug", "old", "epic"]);
    expect(defaultWorkItemType(types, "p1")?.id).toBe("default");
    expect(defaultWorkItemType(types, "p3")).toBeUndefined();
  });

  it("offers active types, and keeps a work item's current one", () => {
    expect(selectableWorkItemTypes(types, "p1").map((type) => type.id)).toEqual(["default", "bug"]);
    expect(selectableWorkItemTypes(types, "p1", "old").map((type) => type.id)).toEqual(["default", "bug", "old"]);
  });

  it("reads the API's error messages", () => {
    expect(workItemTypeErrorMessage({ error: "Nope" })).toBe("Nope");
    expect(workItemTypeErrorMessage({ name: ["Taken"] })).toBe("Taken");
    expect(workItemTypeErrorMessage(undefined)).toBeUndefined();
  });
});
