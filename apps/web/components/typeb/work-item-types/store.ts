/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: work item types (see TYPEB_CHANGES.md). A small store of its own rather than one in the root store: lists,
// group-by columns, the create modal and the settings page all read the same types, and some of them (the group-by
// column helpers) read outside React.

import { sortBy } from "lodash-es";
import { action, makeObservable, observable, runInAction } from "mobx";
import { computedFn } from "mobx-utils";
// plane imports
import {
  WorkItemTypeService,
  defaultWorkItemType,
  projectWorkItemTypes,
  selectableWorkItemTypes,
} from "@plane/services";
import type { TWorkItemType, TWorkItemTypePayload } from "@plane/services";

const service = new WorkItemTypeService();

/** The API's order: level, then name ignoring case, then age. */
const inApiOrder = (types: TWorkItemType[]) =>
  sortBy(types, [(type) => type.level, (type) => type.name.toLowerCase(), (type) => type.created_at]);

export class WorkItemTypeStore {
  typeMap: Record<string, TWorkItemType> = {};
  /** The warning for a drop on a deactivated type's column, translated by the layouts (columns are built outside React). */
  inactiveColumnMessage = "";
  private workspaceRequests = new Map<string, Promise<void>>();
  private projectRequests = new Map<string, Promise<void>>();
  private unknownTypeIds = new Set<string>();

  constructor() {
    makeObservable(this, {
      typeMap: observable,
      inactiveColumnMessage: observable,
      setInactiveColumnMessage: action,
      setTypes: action,
      replaceProjectTypes: action,
      removeType: action,
    });
  }

  // Reads

  getTypeById = (typeId: string | null | undefined): TWorkItemType | undefined =>
    typeId ? this.typeMap[typeId] : undefined;

  /** The project's types, epics included, in the API's order. */
  getProjectTypes = computedFn((projectId: string | null | undefined): TWorkItemType[] =>
    projectId ? inApiOrder(projectWorkItemTypes(Object.values(this.typeMap), projectId)) : []
  );

  /** The types a work item of the project can be given; a work item's current one stays listed. */
  getSelectableTypes = computedFn((projectId: string | null | undefined, currentTypeId?: string | null) =>
    projectId ? selectableWorkItemTypes(this.getProjectTypes(projectId), projectId, currentTypeId) : []
  );

  getDefaultType = computedFn((projectId: string | null | undefined): TWorkItemType | undefined =>
    projectId ? defaultWorkItemType(this.getProjectTypes(projectId), projectId) : undefined
  );

  // Writes to the store

  setTypes = (types: TWorkItemType[]) => {
    for (const type of types) this.typeMap[type.id] = type;
  };

  /** Puts the project's types in place of the ones the store had for it. */
  replaceProjectTypes = (projectId: string, types: TWorkItemType[]) => {
    for (const type of Object.values(this.typeMap)) {
      if (type.project_ids.includes(projectId)) delete this.typeMap[type.id];
    }
    this.setTypes(types);
  };

  removeType = (typeId: string) => {
    delete this.typeMap[typeId];
  };

  setInactiveColumnMessage = (message: string) => {
    this.inactiveColumnMessage = message;
  };

  // Requests

  /** Loads every type of the user's projects, once per workspace (call again with force after a change elsewhere). */
  fetchWorkspaceTypes = (workspaceSlug: string, force = false): Promise<void> => {
    const pending = this.workspaceRequests.get(workspaceSlug);
    if (pending && !force) return pending;
    const request = service
      .listForWorkspace(workspaceSlug)
      .then((types) => this.setTypes(types))
      .catch(() => {
        this.workspaceRequests.delete(workspaceSlug);
      });
    this.workspaceRequests.set(workspaceSlug, request);
    return request;
  };

  fetchProjectTypes = (workspaceSlug: string, projectId: string, force = false): Promise<void> => {
    const key = `${workspaceSlug}/${projectId}`;
    const pending = this.projectRequests.get(key);
    if (pending && !force) return pending;
    const request = service
      .list(workspaceSlug, projectId)
      .then((types) => this.replaceProjectTypes(projectId, types))
      .catch(() => {
        this.projectRequests.delete(key);
      });
    this.projectRequests.set(key, request);
    return request;
  };

  /** Reloads the project's types once for a type the store doesn't know: one made or changed since they loaded. */
  fetchUnknownType = (workspaceSlug: string, projectId: string, typeId: string) => {
    if (this.typeMap[typeId] || this.unknownTypeIds.has(typeId)) return;
    this.unknownTypeIds.add(typeId);
    void this.fetchProjectTypes(workspaceSlug, projectId, true);
  };

  enable = async (workspaceSlug: string, projectId: string) => {
    const types = await service.enable(workspaceSlug, projectId);
    this.replaceProjectTypes(projectId, types);
    return types;
  };

  create = async (workspaceSlug: string, projectId: string, data: TWorkItemTypePayload) => {
    const type = await service.create(workspaceSlug, projectId, data);
    // Making a type the default changes the old default too.
    if (data.is_default) await this.fetchProjectTypes(workspaceSlug, projectId, true);
    else runInAction(() => this.setTypes([type]));
    return type;
  };

  update = async (workspaceSlug: string, projectId: string, typeId: string, data: TWorkItemTypePayload) => {
    const type = await service.update(workspaceSlug, projectId, typeId, data);
    if (data.is_default) await this.fetchProjectTypes(workspaceSlug, projectId, true);
    else runInAction(() => this.setTypes([type]));
    return type;
  };

  remove = async (workspaceSlug: string, projectId: string, typeId: string) => {
    await service.remove(workspaceSlug, projectId, typeId);
    this.removeType(typeId);
  };
}

export const workItemTypeStore = new WorkItemTypeStore();
