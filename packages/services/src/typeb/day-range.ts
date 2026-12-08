/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: the periods the project time summary offers, as the days the work log API filters on.

import type { TWorkLogDayRange } from "./worklog.service";

export const WORK_LOG_PERIODS = ["this_week", "last_week", "this_month", "last_month", "all_time"] as const;
export type TWorkLogPeriod = (typeof WORK_LOG_PERIODS)[number];

/** A local date as YYYY-MM-DD, the form logged_at takes. */
export function toDayString(date: Date): string {
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

const addDays = (date: Date, days: number) => new Date(date.getFullYear(), date.getMonth(), date.getDate() + days);

/**
 * The days a period covers, counted from `today` in local time. Weeks start on `weekStartsOn` (0 Sunday to 6
 * Saturday, as the user's profile has it); "this week" and "this month" end today. "all_time" has no bounds.
 */
export function workLogPeriodRange(period: TWorkLogPeriod, today: Date, weekStartsOn = 1): TWorkLogDayRange {
  const day = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  const weekStart = addDays(day, -((day.getDay() - weekStartsOn + 7) % 7));
  switch (period) {
    case "this_week":
      return { logged_at__gte: toDayString(weekStart), logged_at__lte: toDayString(day) };
    case "last_week":
      return {
        logged_at__gte: toDayString(addDays(weekStart, -7)),
        logged_at__lte: toDayString(addDays(weekStart, -1)),
      };
    case "this_month":
      return {
        logged_at__gte: toDayString(new Date(day.getFullYear(), day.getMonth(), 1)),
        logged_at__lte: toDayString(day),
      };
    case "last_month":
      return {
        logged_at__gte: toDayString(new Date(day.getFullYear(), day.getMonth() - 1, 1)),
        logged_at__lte: toDayString(new Date(day.getFullYear(), day.getMonth(), 0)),
      };
    case "all_time":
      return {};
  }
}
