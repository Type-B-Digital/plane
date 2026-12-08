/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: epics (see TYPEB_CHANGES.md). An epic's progress, from its work items' state groups.

import { observer } from "mobx-react";
import useSWR from "swr";
import { useTranslation } from "@plane/i18n";
import { EpicService } from "@plane/services";
import { STATE_GROUPS } from "@plane/constants";
import type { IState, TEpicAnalytics, TIssue, TStateGroups } from "@plane/types";
import { renderFormattedPayloadDate } from "@plane/utils";
// hooks
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
import { useProjectState } from "@/hooks/store/use-project-state";
// local imports
import { useWorkItemTypes } from "../work-item-types/hooks";
import { isEpicType } from "./hooks";

const epicService = new EpicService();

// The state groups in the order work moves through them, with Plane's own labels and colours.
const GROUPS: { key: keyof TEpicAnalytics; group: TStateGroups }[] = [
  { key: "completed_issues", group: "completed" },
  { key: "started_issues", group: "started" },
  { key: "unstarted_issues", group: "unstarted" },
  { key: "backlog_issues", group: "backlog" },
  { key: "cancelled_issues", group: "cancelled" },
];

const OPEN_GROUPS = new Set<TStateGroups>(["backlog", "unstarted", "started"]);

/** The epic's work items by state group, and the overdue ones, as the API counts them. */
function countByStateGroup(
  childIds: string[],
  getIssueById: (id: string) => TIssue | undefined,
  getStateById: (id: string | null | undefined) => IState | undefined
): TEpicAnalytics {
  const today = renderFormattedPayloadDate(new Date()) ?? "";
  const counts: TEpicAnalytics = {
    backlog_issues: 0,
    unstarted_issues: 0,
    started_issues: 0,
    completed_issues: 0,
    cancelled_issues: 0,
    overdue_issues: 0,
  };
  for (const childId of childIds) {
    const child = getIssueById(childId);
    const group = getStateById(child?.state_id)?.group;
    if (!child || !group) continue;
    counts[`${group}_issues`] += 1;
    if (child.target_date && child.target_date < today && OPEN_GROUPS.has(group)) counts.overdue_issues += 1;
  }
  return counts;
}

type Props = {
  workspaceSlug: string;
  projectId: string;
  epicId: string;
};

/** Done out of all the epic's work items (cancelled ones left out), with a bar per state group. */
export const EpicProgress = observer(function EpicProgress(props: Props) {
  const { workspaceSlug, projectId, epicId } = props;
  const { t } = useTranslation();
  const {
    subIssues: { subIssuesByIssueId },
    issue: { getIssueById },
  } = useIssueDetail();
  const { getStateById } = useProjectState();
  // The epic's work items, once the work items widget has loaded them: counted here, so the panel follows each change
  // as the list shows it. Until then, the API's count.
  const childIds = subIssuesByIssueId(epicId);
  const { data: fetched } = useSWR(childIds ? null : ["typeb-epic-progress", workspaceSlug, projectId, epicId], () =>
    epicService.analytics(workspaceSlug, projectId, epicId)
  );
  const data = childIds ? countByStateGroup(childIds, getIssueById, getStateById) : fetched;

  if (!data) return null;
  const total = GROUPS.reduce((sum, group) => sum + data[group.key], 0);
  const counted = total - data.cancelled_issues;
  const percent = counted > 0 ? Math.round((data.completed_issues / counted) * 100) : 0;

  return (
    <section className="flex flex-col gap-2 rounded-lg border border-subtle bg-layer-2 px-4 py-3">
      <div className="flex items-center justify-between gap-4">
        <h4 className="text-body-sm-medium text-primary">{t("epic.typeb.progress.title")}</h4>
        <span className="text-body-xs-regular text-tertiary">
          {total === 0
            ? t("epic.typeb.progress.empty")
            : t("epic.typeb.progress.summary", { done: data.completed_issues, total: counted, percent })}
        </span>
      </div>
      {total > 0 && (
        <>
          <div className="flex h-2 w-full overflow-hidden rounded-full bg-layer-3">
            {GROUPS.map(
              (group) =>
                data[group.key] > 0 && (
                  <div
                    key={group.key}
                    style={{
                      width: `${(data[group.key] / total) * 100}%`,
                      backgroundColor: STATE_GROUPS[group.group].color,
                    }}
                    title={`${STATE_GROUPS[group.group].label}: ${data[group.key]}`}
                  />
                )
            )}
          </div>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-caption-md-regular text-tertiary">
            {GROUPS.map((group) => (
              <span key={group.key} className="flex items-center gap-1.5">
                <span className="size-2 rounded-full" style={{ backgroundColor: STATE_GROUPS[group.group].color }} />
                {STATE_GROUPS[group.group].label} {data[group.key]}
              </span>
            ))}
            {data.overdue_issues > 0 && (
              <span className="text-danger-primary">
                {t("epic.typeb.progress.overdue", { count: data.overdue_issues })}
              </span>
            )}
          </div>
        </>
      )}
    </section>
  );
});

/** The progress panel, for a work item that is an epic. */
export const EpicProgressIfEpic = observer(function EpicProgressIfEpic(
  props: Omit<Props, "epicId"> & { issueId: string }
) {
  const { workspaceSlug, projectId, issueId } = props;
  const {
    issue: { getIssueById },
  } = useIssueDetail();
  const typeId = getIssueById(issueId)?.type_id;
  useWorkItemTypes(workspaceSlug);
  if (!isEpicType(typeId)) return null;
  return <EpicProgress workspaceSlug={workspaceSlug} projectId={projectId} epicId={issueId} />;
});
