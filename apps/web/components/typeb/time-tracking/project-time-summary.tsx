/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: work logs (time tracking). See TYPEB_CHANGES.md.

import { useMemo, useState } from "react";
import { observer } from "mobx-react";
import Link from "next/link";
// plane imports
import { Avatar } from "@makeplane/propel/components/avatar";
import { Button } from "@makeplane/propel/components/button";
import { useTranslation } from "@plane/i18n";
import { formatDuration, formatHours, WORK_LOG_PERIODS, workLogPeriodRange } from "@plane/services";
import type { TWorkLogPeriod } from "@plane/services";
import { generateWorkItemLink, getFileURL } from "@plane/utils";
// hooks
import { useMember } from "@/hooks/store/use-member";
import { useProject } from "@/hooks/store/use-project";
import { useUserProfile } from "@/hooks/store/user";
// local imports
import { useWorkLogSummary } from "./use-work-logs";
import { WorkLogExports } from "./work-log-exports";

type Props = {
  workspaceSlug: string;
  projectId: string;
};

/** The project's logged time for a period: in all, per member and per work item, with a timesheet export. */
export const ProjectTimeSummary = observer(function ProjectTimeSummary(props: Props) {
  const { workspaceSlug, projectId } = props;
  const { t, currentLocale } = useTranslation();
  // store hooks
  const { getUserDetails } = useMember();
  const { getProjectIdentifierById } = useProject();
  const { data: userProfile } = useUserProfile();
  // states
  const [period, setPeriod] = useState<TWorkLogPeriod>("this_week");
  // derived values
  const weekStartsOn = userProfile?.start_of_the_week ?? 1;
  const range = useMemo(() => workLogPeriodRange(period, new Date(), weekStartsOn), [period, weekStartsOn]);
  const { data: summary, isLoading } = useWorkLogSummary(workspaceSlug, projectId, range, true);
  const projectIdentifier = getProjectIdentifierById(projectId);

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center gap-1" role="group" aria-label={t("work_logs.summary.period")}>
        {WORK_LOG_PERIODS.map((option) => (
          <Button
            key={option}
            stretch="auto"
            variant={option === period ? "secondary" : "ghost"}
            size="sm"
            label={t(`work_logs.summary.periods.${option}`)}
            aria-pressed={option === period}
            onClick={() => setPeriod(option)}
          />
        ))}
      </div>

      <div className="grid grid-cols-2 gap-3">
        <div className="flex flex-col gap-1 rounded-lg border border-subtle p-4">
          <span className="text-caption-md-medium text-tertiary">{t("work_logs.summary.total")}</span>
          <span className="text-h5-semibold text-primary">{formatDuration(summary?.duration ?? 0)}</span>
          <span className="text-caption-sm-regular text-tertiary">
            {t("work_logs.summary.hours", { hours: formatHours(summary?.duration ?? 0, currentLocale) })}
          </span>
        </div>
        <div className="flex flex-col gap-1 rounded-lg border border-subtle p-4">
          <span className="text-caption-md-medium text-tertiary">{t("work_logs.summary.entries_label")}</span>
          <span className="text-h5-semibold text-primary">{summary?.entries ?? 0}</span>
        </div>
      </div>

      {!isLoading && summary?.entries === 0 ? (
        <p className="text-body-xs-regular text-tertiary">{t("work_logs.summary.empty")}</p>
      ) : (
        <>
          <section className="flex flex-col gap-2">
            <h3 className="text-body-sm-semibold text-primary">{t("work_logs.summary.by_member")}</h3>
            <ul className="flex flex-col divide-y divide-subtle rounded-lg border border-subtle">
              {summary?.members.map((row) => {
                const member = getUserDetails(row.member_id);
                const name = member?.display_name ?? t("work_logs.former_member");
                return (
                  <li key={row.member_id} className="flex items-center gap-3 px-4 py-2.5">
                    <Avatar
                      alt={name}
                      fallback={name[0]?.toUpperCase()}
                      size="xs"
                      src={getFileURL(member?.avatar_url ?? "")}
                    />
                    <span className="grow truncate text-body-xs-medium text-primary">{name}</span>
                    <span className="text-caption-sm-regular text-tertiary">
                      {t("work_logs.summary.entries", { count: row.entries })}
                    </span>
                    <span className="w-20 text-right text-body-xs-semibold text-primary">
                      {formatDuration(row.duration)}
                    </span>
                  </li>
                );
              })}
            </ul>
          </section>

          <section className="flex flex-col gap-2">
            <h3 className="text-body-sm-semibold text-primary">{t("work_logs.summary.by_work_item")}</h3>
            <ul className="flex flex-col divide-y divide-subtle rounded-lg border border-subtle">
              {summary?.work_items.map((row) => (
                <li key={row.issue_id} className="flex items-center gap-3 px-4 py-2.5">
                  <Link
                    href={generateWorkItemLink({
                      workspaceSlug,
                      projectId,
                      issueId: row.issue_id,
                      projectIdentifier,
                      sequenceId: row.sequence_id,
                    })}
                    className="flex min-w-0 grow items-center gap-2 hover:underline"
                  >
                    <span className="shrink-0 text-caption-md-medium text-tertiary">
                      {projectIdentifier}-{row.sequence_id}
                    </span>
                    <span className="truncate text-body-xs-medium text-primary">{row.name}</span>
                  </Link>
                  <span className="text-caption-sm-regular text-tertiary">
                    {t("work_logs.summary.entries", { count: row.entries })}
                  </span>
                  <span className="w-20 text-right text-body-xs-semibold text-primary">
                    {formatDuration(row.duration)}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        </>
      )}

      <WorkLogExports workspaceSlug={workspaceSlug} projectId={projectId} range={range} />
    </div>
  );
});
