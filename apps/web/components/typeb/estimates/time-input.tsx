/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
// plane imports
import { InputField } from "@makeplane/propel/components/input-field";
import { useTranslation } from "@plane/i18n";
// local imports
import { joinMinutes, splitMinutes } from "./helpers";

type TEstimateTimeInputProps = {
  /** The value in whole minutes, as a time estimate keeps it. */
  value?: string;
  size?: "lg" | "xl";
  handleEstimateInputValue: (value: string) => void;
};

// Up to 9999 hours; minutes past 59 belong in the hours field.
const MAX_HOURS_DIGITS = 4;
const MAX_MINUTES = 59;

/** A time estimate's value as hours and minutes. Reports whole minutes ("90" for 1h 30m), or "" while both are empty. */
export function EstimateTimeInput(props: TEstimateTimeInputProps) {
  const { value, size = "xl", handleEstimateInputValue } = props;
  // i18n
  const { t } = useTranslation();
  // states
  const [fields, setFields] = useState(() => splitMinutes(value));
  const [lastValue, setLastValue] = useState(value);

  // Follow a value set from outside, such as a reset, but not the one these fields just reported.
  if (value !== lastValue) {
    setLastValue(value);
    if ((value ?? "") !== joinMinutes(fields.hours, fields.minutes)) setFields(splitMinutes(value));
  }

  const handleChange = (field: "hours" | "minutes", input: string) => {
    const digits = input.replace(/\D/g, "");
    if (field === "hours" && digits.length > MAX_HOURS_DIGITS) return;
    if (field === "minutes" && Number(digits) > MAX_MINUTES) return;
    const next = { ...fields, [field]: digits };
    setFields(next);
    handleEstimateInputValue(joinMinutes(next.hours, next.minutes));
  };

  return (
    <div className="flex w-full items-center gap-2">
      <div className="min-w-0 flex-1">
        <InputField
          size={size}
          orientation="vertical"
          value={fields.hours}
          onChange={(e) => handleChange("hours", e.target.value)}
          inputMode="numeric"
          placeholder="0"
          aria-label={t("project_settings.estimates.systems.time.hours")}
          endIcon={<span className="text-body-xs-regular text-tertiary">h</span>}
          // oxlint-disable-next-line jsx-a11y/no-autofocus -- like the points and categories inputs, which focus on open
          autoFocus
        />
      </div>
      <div className="min-w-0 flex-1">
        <InputField
          size={size}
          orientation="vertical"
          value={fields.minutes}
          onChange={(e) => handleChange("minutes", e.target.value)}
          inputMode="numeric"
          placeholder="0"
          aria-label={t("project_settings.estimates.systems.time.minutes")}
          endIcon={<span className="text-body-xs-regular text-tertiary">m</span>}
        />
      </div>
    </div>
  );
}
