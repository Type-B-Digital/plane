/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: work item types (see TYPEB_CHANGES.md).

import { useEffect } from "react";
import { useParams } from "next/navigation";
import { useTranslation } from "@plane/i18n";
// hooks
import { useProject } from "@/hooks/store/use-project";
// local imports
import { workItemTypeStore } from "./store";

/** The type store, with the types of the user's projects in the workspace loaded. Read it inside an observer. */
export function useWorkItemTypes(workspaceSlug?: string) {
  const params = useParams();
  const slug = workspaceSlug ?? params.workspaceSlug?.toString();
  useEffect(() => {
    if (slug) void workItemTypeStore.fetchWorkspaceTypes(slug);
  }, [slug]);
  return workItemTypeStore;
}

/** For work item layouts: reloads the types of the URL's project (across projects, all of them) each time a layout
 * mounts, since someone else may have added or changed one since they loaded. */
export function useFreshWorkItemTypes() {
  const params = useParams();
  const { t } = useTranslation();
  const slug = params.workspaceSlug?.toString();
  const projectId = params.projectId?.toString();
  useEffect(() => {
    if (!slug) return;
    if (projectId) void workItemTypeStore.fetchProjectTypes(slug, projectId, true);
    else void workItemTypeStore.fetchWorkspaceTypes(slug, true);
  }, [slug, projectId]);
  const inactiveColumnMessage = t("work_item_types.typeb.inactive_column");
  useEffect(() => {
    workItemTypeStore.setInactiveColumnMessage(inactiveColumnMessage);
  }, [inactiveColumnMessage]);
}

/** Whether the project (the one in the URL when none is given) has work item types on. */
export function useIsWorkItemTypesEnabled(projectId?: string | null): boolean {
  const params = useParams();
  const { getProjectById } = useProject();
  const id = projectId ?? params.projectId?.toString();
  return Boolean(id && getProjectById(id)?.is_issue_type_enabled);
}
