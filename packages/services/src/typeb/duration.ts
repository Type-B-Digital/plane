/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: turning what people type for time spent into the minutes the work log API takes, and back.

const HOURS = "(?:h|hr|hrs|hour|hours)";
const MINUTES = "(?:m|min|mins|minute|minutes)";
const NUMBER = "(\\d+(?:[.,]\\d+)?)";

/** "1.5", "2": a bare number is hours, as in most timesheets. */
const BARE_HOURS = new RegExp(`^${NUMBER}$`);
/** "1:30". */
const CLOCK = /^(\d+):([0-5]\d)$/;
/** "1h 30m", "1.5h", "45m", "2 hours 5 minutes". */
const UNITS = new RegExp(`^(?:${NUMBER}\\s*${HOURS})?\\s*(?:${NUMBER}\\s*${MINUTES})?$`);
/** "1h30", "1h 30": minutes after hours need no unit. */
const HOURS_THEN_MINUTES = new RegExp(`^(\\d+)\\s*${HOURS}\\s*(\\d+)$`);

const toNumber = (value: string | undefined) => (value ? Number(value.replace(",", ".")) : 0);

/**
 * The minutes in a duration someone typed, or null if it isn't one (or is zero).
 *
 * Takes hours and minutes with units ("1h 30m", "1.5h", "45m", "2 hours"), clock time ("1:30"), hours followed by
 * minutes without a unit ("1h30"), and bare numbers, which are hours ("1.5" is 90 minutes). Rounds to the minute.
 */
export function parseDuration(input: string): number | null {
  const text = input.trim().toLowerCase();
  if (!text) return null;

  let minutes: number | null = null;
  const bare = BARE_HOURS.exec(text);
  const clock = CLOCK.exec(text);
  const hoursThenMinutes = HOURS_THEN_MINUTES.exec(text);
  const units = UNITS.exec(text);
  if (bare) minutes = toNumber(bare[1]) * 60;
  else if (clock) minutes = toNumber(clock[1]) * 60 + toNumber(clock[2]);
  else if (hoursThenMinutes) minutes = toNumber(hoursThenMinutes[1]) * 60 + toNumber(hoursThenMinutes[2]);
  else if (units && (units[1] || units[2])) minutes = toNumber(units[1]) * 60 + toNumber(units[2]);

  if (minutes === null || !Number.isFinite(minutes)) return null;
  const rounded = Math.round(minutes);
  return rounded > 0 ? rounded : null;
}

/** Minutes as hours and minutes: 45 → "45m", 60 → "1h", 90 → "1h 30m", 1500 → "25h". */
export function formatDuration(minutes: number): string {
  const total = Math.max(0, Math.round(minutes));
  const hours = Math.floor(total / 60);
  const rest = total % 60;
  if (hours === 0) return `${rest}m`;
  return rest === 0 ? `${hours}h` : `${hours}h ${rest}m`;
}

/**
 * Minutes as decimal hours, to two places, in the reader's locale: 90 → "1.5" ("1,5" in German), 100 → "1.67",
 * 120 → "2". The app's languages are locale codes Intl knows, except "ua" (Ukrainian), which is mapped to "uk".
 */
export function formatHours(minutes: number, locale = "en"): string {
  const tag = locale === "ua" ? "uk" : locale;
  const format = (language: string) =>
    new Intl.NumberFormat(language, { maximumFractionDigits: 2, useGrouping: false }).format(minutes / 60);
  try {
    return format(tag);
  } catch {
    return format("en");
  }
}
