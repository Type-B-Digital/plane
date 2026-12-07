/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import { formatDuration, formatHours, parseDuration } from "./duration";

describe("parseDuration", () => {
  it.each([
    ["1h", 60],
    ["1h 30m", 90],
    ["1h30m", 90],
    ["1.5h", 90],
    ["1,5h", 90],
    ["0.25h", 15],
    ["45m", 45],
    ["45 min", 45],
    ["45 minutes", 45],
    ["2 hours", 120],
    ["2 hours 5 minutes", 125],
    ["2hrs 5mins", 125],
    ["1H 30M", 90],
    ["  1h   30m  ", 90],
    ["1h30", 90],
    ["1h 30", 90],
    ["1:30", 90],
    ["0:05", 5],
    ["10:00", 600],
    ["1.5", 90],
    ["2", 120],
    ["1,25", 75],
    ["90m", 90],
    ["1.005", 60],
  ])("reads %j as %i minutes", (input, minutes) => {
    expect(parseDuration(input)).toBe(minutes);
  });

  it.each([
    "",
    "   ",
    "abc",
    "0",
    "0h",
    "0m",
    "-1",
    "-1h",
    "1:75",
    "1:5",
    "h",
    "1d",
    "1 week",
    "1h 30m 20s",
    "1.2.3",
    "30m 1h",
  ])("refuses %j", (input) => {
    expect(parseDuration(input)).toBeNull();
  });

  it("rounds to the minute", () => {
    expect(parseDuration("0.01h")).toBe(1);
    expect(parseDuration("0.001h")).toBeNull();
  });
});

describe("formatDuration", () => {
  it.each([
    [0, "0m"],
    [1, "1m"],
    [45, "45m"],
    [60, "1h"],
    [90, "1h 30m"],
    [125, "2h 5m"],
    [1500, "25h"],
    [89.6, "1h 30m"],
    [-5, "0m"],
  ])("writes %d minutes as %j", (minutes, text) => {
    expect(formatDuration(minutes)).toBe(text);
  });

  it("reads back what it writes", () => {
    for (const minutes of [1, 30, 59, 60, 61, 90, 480, 10080]) {
      expect(parseDuration(formatDuration(minutes))).toBe(minutes);
    }
  });
});

describe("formatHours", () => {
  it.each([
    [0, "0"],
    [30, "0.5"],
    [90, "1.5"],
    [100, "1.67"],
    [120, "2"],
    [600_000, "10000"],
  ])("writes %d minutes as %j hours", (minutes, hours) => {
    expect(formatHours(minutes)).toBe(hours);
  });

  it("uses the reader's decimal separator", () => {
    expect(formatHours(90, "de")).toBe("1,5");
    expect(formatHours(90, "fr")).toBe("1,5");
    expect(formatHours(90, "ja")).toBe("1.5");
    expect(formatHours(90, "ua")).toBe("1,5");
  });

  it("falls back to English for a language Intl doesn't know", () => {
    expect(formatHours(90, "not a locale!")).toBe("1.5");
  });
});
