/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import type { TFileSignedURLResponse } from "@plane/types";
import { generateFileUploadPayload, getAssetIdFromUrl } from "./helper";

describe("getAssetIdFromUrl", () => {
  it.each([
    ["https://cdn.plane.so/ws-id/abc-image.png", "abc-image.png"],
    ["https://cdn.plane.so/ws-id/image.png?id=5614&token=xyz", "image.png"],
    ["https://cdn.plane.so/ws-id/10315?size=medium", "10315"],
    ["https://cdn.plane.so/ws-id/thumb.png#frag", "thumb.png"],
    ["https://cdn.plane.so/ws-id/image.png/?id=5614", "image.png"],
    ["asset-uuid", "asset-uuid"],
  ])("extracts asset id from %j", (input, expected) => {
    expect(getAssetIdFromUrl(input)).toBe(expected);
  });

  // the key is placed in an API path, so it must always be a single, plain path segment
  it.each([
    ["https://cdn.plane.so/ws-id/..", ""],
    ["https://cdn.plane.so/ws-id/%2e%2e/", ""],
    ["https://cdn.plane.so/ws-id/a%2Fb", ""],
    ["https://cdn.plane.so/ws-id/a%5cb", ""],
    ["https://cdn.plane.so/ws-id/a\\b", "b"],
    ["https://cdn.plane.so/ws-id/a\tb.png", "ab.png"],
    ["custom://cdn.plane.so/ws-id/a\\b", ""],
    ["https://", ""],
  ])("keeps the key of %j to a single path segment", (input, expected) => {
    expect(getAssetIdFromUrl(input)).toBe(expected);
  });
});

describe("generateFileUploadPayload", () => {
  const file = new File(["hello"], "hello.txt", { type: "text/plain" });

  it("builds the multipart form for a presigned POST", () => {
    const response = {
      asset_id: "a",
      asset_url: "/a",
      upload_data: { url: "https://s3.example/uploads", fields: { "Content-Type": "text/plain", key: "ws/a.txt" } },
    } as unknown as TFileSignedURLResponse;

    const payload = generateFileUploadPayload(response, file);

    expect(payload).toBeInstanceOf(FormData);
    const form = payload as FormData;
    expect(form.get("key")).toBe("ws/a.txt");
    expect(form.get("Content-Type")).toBe("text/plain");
    expect(form.get("file")).toBeInstanceOf(File);
  });

  it("returns the raw file and the signed headers for a presigned PUT", () => {
    const response: TFileSignedURLResponse = {
      asset_id: "a",
      asset_url: "/a",
      upload_data: {
        url: "https://r2.example/uploads/ws/a.txt?sig",
        method: "PUT",
        headers: { "Content-Type": "text/plain" },
      },
    };

    expect(generateFileUploadPayload(response, file)).toEqual({
      method: "PUT",
      file,
      headers: { "Content-Type": "text/plain" },
    });
  });
});
