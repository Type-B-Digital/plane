/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { AppError } from "@/lib/errors";
import type { HocusPocusServerContext, TDocumentTypes } from "@/types";
// Type B: API page writes (see TYPEB_CHANGES.md)
import { getTypeBPageService } from "@/typeb/context";
// services
import { ProjectPageService } from "./project-page.service";

export const getPageService = (documentType: TDocumentTypes, context: HocusPocusServerContext) => {
  // Type B: a document opened for an API write loads from the content the API sent, not from the API.
  const typebPageService = getTypeBPageService(context);
  if (typebPageService) return typebPageService;

  if (documentType === "project_page") {
    return new ProjectPageService({
      workspaceSlug: context.workspaceSlug,
      projectId: context.projectId,
      cookie: context.cookie,
    });
  }

  throw new AppError(`Invalid document type ${documentType} provided.`);
};
