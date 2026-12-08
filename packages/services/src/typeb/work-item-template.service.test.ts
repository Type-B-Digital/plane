/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import type { TWorkItemTemplate } from "./work-item-template.service";
import {
  WorkItemTemplateService,
  applyWorkItemTemplate,
  workItemTemplateFormValues,
} from "./work-item-template.service";

type TRequests = Record<"get" | "post" | "patch" | "delete", ReturnType<typeof vi.fn>>;

/** The service with its HTTP methods replaced, so each test sees the paths and bodies it sends. */
function stubbed() {
  const service = new WorkItemTemplateService("https://plane.example.com");
  const requests = service as unknown as TRequests;
  for (const method of ["get", "post", "patch", "delete"] as const) {
    requests[method] = vi.fn().mockResolvedValue({ data: { method } });
  }
  return { service, requests };
}

const BASE = "/api/workspaces/acme/projects/p1/work-item-templates/";

function template(data: Partial<TWorkItemTemplate["template_data"]> = {}): TWorkItemTemplate {
  return {
    id: "t1",
    name: "Bug report",
    short_description: "",
    template_type: "workitem",
    project: "p1",
    workspace: "w1",
    created_by: null,
    updated_by: null,
    created_at: "",
    updated_at: "",
    template_data: {
      name: "",
      description_html: "",
      priority: "none",
      state: {},
      type: {},
      estimate_point: {},
      assignees: [],
      labels: [],
      modules: [],
      properties: [],
      ...data,
    },
  };
}

describe("WorkItemTemplateService", () => {
  let service: WorkItemTemplateService;
  let requests: TRequests;

  beforeEach(() => {
    ({ service, requests } = stubbed());
  });

  it("lists, gets, creates, updates and deletes a project's templates at the app's endpoints", async () => {
    await expect(service.list("acme", "p1")).resolves.toEqual({ method: "get" });
    expect(requests.get).toHaveBeenCalledWith(BASE);

    await service.retrieve("acme", "p1", "t1");
    expect(requests.get).toHaveBeenCalledWith(`${BASE}t1/`);

    await service.retrieveById("acme", "t1");
    expect(requests.get).toHaveBeenCalledWith("/api/workspaces/acme/work-item-templates/t1/");

    await service.create("acme", "p1", { name: "Bug", template_data: { priority: "high" } });
    expect(requests.post).toHaveBeenCalledWith(BASE, { name: "Bug", template_data: { priority: "high" } });

    await service.update("acme", "p1", "t1", { name: "Bugs" });
    expect(requests.patch).toHaveBeenCalledWith(`${BASE}t1/`, { name: "Bugs" });

    await expect(service.remove("acme", "p1", "t1")).resolves.toBeUndefined();
    expect(requests.delete).toHaveBeenCalledWith(`${BASE}t1/`);
  });

  it("rejects with the API's error body", async () => {
    requests.post.mockRejectedValue({ response: { data: { error: "Only project admins" } } });

    await expect(service.create("acme", "p1", { name: "x" })).rejects.toEqual({ error: "Only project admins" });
  });
});

describe("workItemTemplateFormValues", () => {
  it("turns a template into the create form's values", () => {
    const values = workItemTemplateFormValues(
      template({
        name: "Bug: ",
        description_html: "<p>Steps</p>",
        priority: "high",
        state: { id: "s1", name: "Todo" },
        estimate_point: { id: "e1", value: "90" },
        assignees: [{ id: "u1" }],
        labels: [{ id: "l1" }, { id: "l2" }],
        modules: [{ id: "m1" }],
      })
    );

    expect(values).toEqual({
      project_id: "p1",
      name: "Bug: ",
      description_html: "<p>Steps</p>",
      priority: "high",
      state_id: "s1",
      type_id: null,
      estimate_point: "e1",
      assignee_ids: ["u1"],
      label_ids: ["l1", "l2"],
      module_ids: ["m1"],
    });
  });

  it("leaves what the template doesn't set to the form's defaults", () => {
    expect(workItemTemplateFormValues(template())).toEqual({
      project_id: "p1",
      name: "",
      description_html: "<p></p>",
      priority: "none",
      state_id: "",
      type_id: null,
      estimate_point: null,
      assignee_ids: [],
      label_ids: [],
      module_ids: null,
    });
  });
});

describe("applyWorkItemTemplate", () => {
  it("starts the form over from the template", () => {
    const applied = applyWorkItemTemplate(
      {},
      template({ name: "Bug: ", priority: "high", state: { id: "s1" }, labels: [{ id: "l1" }] })
    );

    expect(applied).toMatchObject({
      project_id: "p1",
      name: "Bug: ",
      priority: "high",
      state_id: "s1",
      label_ids: ["l1"],
      assignee_ids: [],
      module_ids: null,
      cycle_id: null,
      description_html: "<p></p>",
    });
  });

  it("keeps what the form was opened with where the template sets nothing", () => {
    const applied = applyWorkItemTemplate(
      { cycle_id: "c1", state_id: "s9", parent_id: "w9", module_ids: ["m9"], description_html: "<p>Draft</p>" },
      template({ state: {}, modules: [{ id: "m1" }, { id: "m9" }] }),
      "p1"
    );

    expect(applied).toMatchObject({
      cycle_id: "c1",
      state_id: "s9",
      parent_id: "w9",
      module_ids: ["m9", "m1"],
      description_html: "<p>Draft</p>",
    });
  });

  it("puts the template's values over what the form was opened with", () => {
    const applied = applyWorkItemTemplate(
      { state_id: "s9", priority: "low", description_html: "<p>Draft</p>" },
      template({ state: { id: "s1" }, priority: "urgent", description_html: "<p>Steps</p>" })
    );

    expect(applied).toMatchObject({ state_id: "s1", priority: "urgent", description_html: "<p>Steps</p>" });
  });

  it("keeps only project-free fields from a form opened in another project", () => {
    const applied = applyWorkItemTemplate(
      {
        project_id: "p9",
        cycle_id: "c9",
        state_id: "s9",
        parent_id: "w9",
        module_ids: ["m9"],
        label_ids: ["l9"],
        priority: "low",
        description_html: "<p>Draft</p>",
      },
      template({ modules: [{ id: "m1" }] })
    );

    expect(applied).toMatchObject({
      project_id: "p1",
      cycle_id: null,
      state_id: "",
      parent_id: null,
      module_ids: ["m1"],
      label_ids: [],
      priority: "low",
      description_html: "<p>Draft</p>",
    });
  });

  it("knows the project the form was opened in from the route when the preload names none", () => {
    const preload = { state_id: "s9", cycle_id: "c9" };

    expect(applyWorkItemTemplate(preload, template(), "p1")).toMatchObject({ state_id: "s9", cycle_id: "c9" });
    expect(applyWorkItemTemplate(preload, template(), "p9")).toMatchObject({ state_id: "", cycle_id: null });
  });
});
