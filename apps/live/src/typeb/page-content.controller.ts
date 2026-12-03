/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { Hocuspocus } from "@hocuspocus/server";
import express from "express";
import type { Request, Response } from "express";
import { z } from "zod";
import { Controller, Middleware, Post } from "@plane/decorators";
import { logger } from "@plane/logger";
import { applyPageContentChange } from "./page-content";
import { requireStrongSecretKey } from "./secret";

/**
 * The API sends page writes with this content type, so the server-wide JSON parser (100 KB limit) skips them and
 * the route parses them itself with a limit that fits a page: stored content is capped at 10 MB, base64 adds a third.
 */
export const PAGE_CONTENT_MEDIA_TYPE = "application/vnd.typeb.page-content+json";
const parsePageContentBody = express.json({ type: PAGE_CONTENT_MEDIA_TYPE, limit: "30mb" });

const pageContentSchema = z
  .object({
    workspace_slug: z.string().min(1),
    project_id: z.string().uuid(),
    user_id: z.string().uuid(),
    current: z.object({
      description_binary: z.string(),
      description_html: z.string(),
      name: z.string(),
    }),
    description_html: z.string().optional(),
    name: z.string().optional(),
  })
  .refine((body) => body.description_html !== undefined || body.name !== undefined, {
    message: "Send description_html, name or both.",
  });

/** Type B: lets the API change a page's content and title through the live document. */
@Controller("/typeb/pages")
export class TypeBPageContentController {
  [key: string]: unknown;
  private readonly hocusPocusServer: Hocuspocus;

  constructor(hocusPocusServer: Hocuspocus) {
    this.hocusPocusServer = hocusPocusServer;
  }

  // Middleware runs bottom to top: the secret is checked before a large body is parsed.
  @Post("/:pageId/content")
  @Middleware(parsePageContentBody)
  @Middleware(requireStrongSecretKey)
  async replaceContent(req: Request, res: Response) {
    const pageId = z.string().uuid().safeParse(req.params.pageId);
    const body = pageContentSchema.safeParse(req.body);
    if (!pageId.success || !body.success) {
      res.status(400).json({
        error: "Invalid request",
        issues: [...(pageId.error?.issues ?? []), ...(body.error?.issues ?? [])].map((issue) => ({
          path: issue.path.join("."),
          message: issue.message,
        })),
      });
      return;
    }

    const { workspace_slug, project_id, user_id, current, description_html, name } = body.data;
    try {
      const result = await applyPageContentChange(this.hocusPocusServer, {
        pageId: pageId.data,
        workspaceSlug: workspace_slug,
        projectId: project_id,
        userId: user_id,
        current: {
          binary: new Uint8Array(Buffer.from(current.description_binary, "base64")),
          html: current.description_html,
          name: current.name,
        },
        change: { descriptionHTML: description_html, name },
      });
      res.status(200).json(result);
    } catch (error) {
      logger.error(`TYPEB: could not apply an API write to page ${pageId.data}`, error);
      res.status(500).json({ error: "Could not apply the change to the page." });
    }
  }
}
