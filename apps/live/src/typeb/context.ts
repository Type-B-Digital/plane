/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { HocusPocusServerContext } from "@/types";
import type { PreloadedPageService } from "./preloaded-page-service";

/** The context of a document connection opened for an API write. */
export type TypeBApiWriteContext = HocusPocusServerContext & {
  typebPageService: PreloadedPageService;
};

/** The page service of an API write's connection, or undefined for any other connection. */
export const getTypeBPageService = (context: unknown): PreloadedPageService | undefined =>
  (context as Partial<TypeBApiWriteContext> | null | undefined)?.typebPageService;
