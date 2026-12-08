/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B (see TYPEB_CHANGES.md): an epic's page. An epic is a work item, so this goes to the work item's page, which
// shows the epic's progress and its work items; as Plane's own work item route does.

import { redirect } from "react-router";
import { useTranslation } from "@plane/i18n";
import { EmptyStateDetailed } from "@plane/blocks/empty-state";
// components
import { LogoSpinner } from "@/components/common/logo-spinner";
// services
import { IssueService } from "@/services/issue/issue.service";
// local imports
import type { Route } from "./+types/project-epic-detail";

const issueService = new IssueService();

export async function clientLoader({ params }: Route.ClientLoaderArgs) {
  const { workspaceSlug, projectId, epicId } = params;
  try {
    const data = await issueService.getIssueMetaFromURL(workspaceSlug, projectId, epicId);
    if (data) throw redirect(`/${workspaceSlug}/browse/${data.project_identifier}-${data.sequence_id}`);
    return { error: true };
  } catch (error) {
    if (error instanceof Response) throw error;
    return { error: true };
  }
}

export default function ProjectEpicDetailPage({ loaderData }: Route.ComponentProps) {
  const { t } = useTranslation();
  if (loaderData.error) {
    return (
      <div className="flex size-full items-center justify-center">
        <EmptyStateDetailed
          align="center"
          assetKey="work-item"
          assetClassName="size-40"
          title={t("issue.empty_state.issue_detail.title")}
          description={t("issue.empty_state.issue_detail.description")}
        />
      </div>
    );
  }
  return (
    <div className="flex size-full items-center justify-center">
      <LogoSpinner />
    </div>
  );
}
