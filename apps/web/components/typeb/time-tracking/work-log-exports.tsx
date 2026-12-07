/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: work logs (time tracking). See TYPEB_CHANGES.md.

import { useState } from "react";
import { observer } from "mobx-react";
// plane imports
import { Badge } from "@makeplane/propel/components/badge";
import { Button } from "@makeplane/propel/components/button";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import type { TWorkLogDayRange, TWorkLogExport } from "@plane/services";
import { renderFormattedDate, renderFormattedTime } from "@plane/utils";
// local imports
import { useWorkLogExports, workLogErrorMessage, workLogService } from "./use-work-logs";

type Props = {
  workspaceSlug: string;
  projectId: string;
  range: TWorkLogDayRange;
};

const STATUS_VARIANT: Record<TWorkLogExport["status"], "neutral" | "brand" | "success" | "danger"> = {
  queued: "neutral",
  processing: "brand",
  completed: "success",
  failed: "danger",
};

/** Exports the project's logs for the period as a CSV timesheet, through Plane's exporter, and lists recent exports. */
export const WorkLogExports = observer(function WorkLogExports(props: Props) {
  const { workspaceSlug, projectId, range } = props;
  const { t } = useTranslation();
  // states
  const [isRequesting, setIsRequesting] = useState(false);
  // derived values
  const { data: exports, mutate } = useWorkLogExports(workspaceSlug, true);

  const handleExport = async () => {
    setIsRequesting(true);
    try {
      const requested = await workLogService.requestExport(workspaceSlug, {
        provider: "csv",
        project: [projectId],
        ...range,
      });
      await mutate((current) => [requested, ...(current ?? [])], { revalidate: false });
      setToast({ type: "success", title: t("work_logs.export.queued") });
    } catch (error) {
      setToast({
        type: "error",
        title: t("work_logs.toasts.error_title"),
        message: workLogErrorMessage(error) ?? t("work_logs.toasts.error_message"),
      });
    } finally {
      setIsRequesting(false);
    }
  };

  return (
    <section className="flex flex-col gap-3">
      <div className="flex items-start justify-between gap-4">
        <div className="flex flex-col gap-1">
          <h3 className="text-body-sm-semibold text-primary">{t("work_logs.export.title")}</h3>
          <p className="text-body-xs-regular text-tertiary">{t("work_logs.export.description")}</p>
        </div>
        <Button
          stretch="auto"
          variant="secondary"
          size="sm"
          label={t("work_logs.export.button")}
          loading={isRequesting}
          onClick={() => void handleExport()}
        />
      </div>
      {exports && exports.length > 0 && (
        <ul className="flex flex-col divide-y divide-subtle rounded-lg border border-subtle">
          {exports.map((item) => (
            <li key={item.id} className="flex items-center gap-3 px-4 py-2.5">
              <span className="grow text-body-xs-regular text-secondary">
                {/* A Date, not the ISO string: the string's date part is the UTC day, not the reader's. */}
                {renderFormattedDate(new Date(item.created_at))} {renderFormattedTime(item.created_at)} ·{" "}
                {item.provider.toUpperCase()}
              </span>
              <Badge
                variant={STATUS_VARIANT[item.status]}
                size="xs"
                label={t(`work_logs.export.status.${item.status}`)}
              />
              {item.status === "completed" && item.url && (
                <a
                  href={item.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-body-xs-medium text-accent-primary hover:underline"
                >
                  {t("work_logs.export.download")}
                </a>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
});
