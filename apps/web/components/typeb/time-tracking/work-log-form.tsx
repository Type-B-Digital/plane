/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: work logs (time tracking). See TYPEB_CHANGES.md.

import { useState } from "react";
import type { FormEvent } from "react";
// plane imports
import { Button } from "@makeplane/propel/components/button";
import { InputField } from "@makeplane/propel/components/input-field";
import { useTranslation } from "@plane/i18n";
import { formatDuration, parseDuration, toDayString } from "@plane/services";
import type { TWorkLog, TWorkLogPayload } from "@plane/services";
// local imports
import { WORK_LOG_MAX_MINUTES } from "./use-work-logs";

type Props = {
  /** The log being changed; a new one when left out. */
  workLog?: TWorkLog;
  onSubmit: (payload: TWorkLogPayload) => Promise<void>;
  onCancel: () => void;
};

/** Time spent, the day, and what it was for. Time is typed freely ("1h 30m", "45m", "1.5") and shown back as read. */
export function WorkLogForm(props: Props) {
  const { workLog, onSubmit, onCancel } = props;
  const { t } = useTranslation();
  // states
  const [duration, setDuration] = useState(workLog ? formatDuration(workLog.duration) : "");
  const [day, setDay] = useState(workLog?.logged_at ?? toDayString(new Date()));
  const [description, setDescription] = useState(workLog?.description ?? "");
  const [showErrors, setShowErrors] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  // derived values
  const today = toDayString(new Date());
  const minutes = parseDuration(duration);
  let durationError: string | undefined;
  if (minutes === null) durationError = t("work_logs.form.duration_invalid");
  else if (minutes > WORK_LOG_MAX_MINUTES)
    durationError = t("work_logs.form.duration_too_long", { duration: formatDuration(WORK_LOG_MAX_MINUTES) });
  const dayError = !day || day > today ? t("work_logs.form.day_invalid") : undefined;

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setShowErrors(true);
    if (durationError || dayError || minutes === null) return;
    setIsSubmitting(true);
    try {
      await onSubmit({ duration: minutes, logged_at: day, description: description.trim() });
    } catch {
      // The caller has told the person what went wrong; the form stays open with their input.
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <form
      className="flex flex-col gap-3 rounded-lg border border-subtle bg-surface-2 p-3"
      onSubmit={(event) => void handleSubmit(event)}
    >
      <InputField
        size="lg"
        orientation="vertical"
        label={t("work_logs.form.duration_label")}
        placeholder={t("work_logs.form.duration_placeholder")}
        value={duration}
        onChange={(event) => setDuration(event.target.value)}
        required
        error={showErrors || duration ? durationError : undefined}
        hint={
          minutes !== null && !durationError
            ? t("work_logs.form.duration_preview", { duration: formatDuration(minutes) })
            : t("work_logs.form.duration_hint")
        }
      />
      <InputField
        size="lg"
        orientation="vertical"
        type="date"
        label={t("work_logs.form.day_label")}
        value={day}
        max={today}
        onChange={(event) => setDay(event.target.value)}
        required
        error={showErrors ? dayError : undefined}
      />
      <InputField
        size="lg"
        orientation="vertical"
        label={t("work_logs.form.description_label")}
        placeholder={t("work_logs.form.description_placeholder")}
        value={description}
        maxLength={10000}
        onChange={(event) => setDescription(event.target.value)}
      />
      <div className="flex items-center justify-end gap-2">
        <Button
          stretch="auto"
          variant="secondary"
          size="sm"
          label={t("common.cancel")}
          onClick={onCancel}
          disabled={isSubmitting}
        />
        <Button
          stretch="auto"
          variant="primary"
          size="sm"
          type="submit"
          label={workLog ? t("work_logs.form.save") : t("work_logs.log_time")}
          loading={isSubmitting}
        />
      </div>
    </form>
  );
}
