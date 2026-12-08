/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import { toDayString, workLogPeriodRange } from "./day-range";

// Wednesday 9 December 2026, late in the day.
const WEDNESDAY = new Date(2026, 11, 9, 23, 30);

describe("workLogPeriodRange", () => {
  it("covers this week up to today, from Monday by default", () => {
    expect(workLogPeriodRange("this_week", WEDNESDAY)).toEqual({
      logged_at__gte: "2026-12-07",
      logged_at__lte: "2026-12-09",
    });
  });

  it("starts weeks on the day the person's profile says", () => {
    expect(workLogPeriodRange("this_week", WEDNESDAY, 0).logged_at__gte).toBe("2026-12-06");
    expect(workLogPeriodRange("this_week", WEDNESDAY, 3).logged_at__gte).toBe("2026-12-09");
    expect(workLogPeriodRange("this_week", WEDNESDAY, 4).logged_at__gte).toBe("2026-12-03");
  });

  it("covers the whole of last week", () => {
    expect(workLogPeriodRange("last_week", WEDNESDAY)).toEqual({
      logged_at__gte: "2026-11-30",
      logged_at__lte: "2026-12-06",
    });
  });

  it("covers this month up to today and the whole of last month", () => {
    expect(workLogPeriodRange("this_month", WEDNESDAY)).toEqual({
      logged_at__gte: "2026-12-01",
      logged_at__lte: "2026-12-09",
    });
    expect(workLogPeriodRange("last_month", WEDNESDAY)).toEqual({
      logged_at__gte: "2026-11-01",
      logged_at__lte: "2026-11-30",
    });
  });

  it("crosses into the previous year", () => {
    const newYear = new Date(2027, 0, 1);
    expect(workLogPeriodRange("last_month", newYear)).toEqual({
      logged_at__gte: "2026-12-01",
      logged_at__lte: "2026-12-31",
    });
    // 1 January 2027 is a Friday.
    expect(workLogPeriodRange("this_week", newYear).logged_at__gte).toBe("2026-12-28");
  });

  it("has no bounds for all time", () => {
    expect(workLogPeriodRange("all_time", WEDNESDAY)).toEqual({});
  });
});

describe("toDayString", () => {
  it("writes a local date as YYYY-MM-DD", () => {
    expect(toDayString(new Date(2026, 0, 5, 0, 1))).toBe("2026-01-05");
  });
});
