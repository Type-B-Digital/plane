/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Time estimates. A time estimate's values are whole minutes ("90" is 1h 30m), and so are the estimate totals of a
// cycle or module in a project that estimates in time: the API sums them as it sums points.

import type { TCycleCompletionChartDistribution } from "@plane/types";
import { convertMinutesToHoursAndMinutes } from "@plane/utils";

/** Minutes as hours and minutes: 90 is "1h 30m", 120 is "2h", 0 is "0h". */
export const formatMinutes = (minutes: number): string => {
  const { hours, minutes: rest } = convertMinutesToHoursAndMinutes(Math.max(Math.round(minutes), 0));
  if (!hours && !rest) return "0h";
  return [hours && `${hours}h`, rest && `${rest}m`].filter(Boolean).join(" ");
};

/** Minutes as hours to two decimals, for charts: 90 is 1.5. */
export const minutesToHours = (minutes: number): number => Math.round((minutes / 60) * 100) / 100;

/** A burn-down chart's minutes as hours. Days still to come stay empty. */
export const chartInHours = (chart: TCycleCompletionChartDistribution): TCycleCompletionChartDistribution =>
  Object.fromEntries(
    Object.entries(chart).map(([date, minutes]) => [date, minutes === null ? null : minutesToHours(minutes)])
  );

/** The hour and minute fields of the time input for a value in minutes; both empty for no value. */
export const splitMinutes = (value: string | undefined): { hours: string; minutes: string } => {
  const total = Number(value);
  if (!value || !Number.isInteger(total) || total <= 0) return { hours: "", minutes: "" };
  const { hours, minutes } = convertMinutesToHoursAndMinutes(total);
  return { hours: hours ? String(hours) : "", minutes: minutes ? String(minutes) : "" };
};

/** Minutes from the time input's hour and minute fields (whole numbers), or "" while both are empty. */
export const joinMinutes = (hours: string, minutes: string): string => {
  if (!hours && !minutes) return "";
  return String(Number(hours || 0) * 60 + Number(minutes || 0));
};
