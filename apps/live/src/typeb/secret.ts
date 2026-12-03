/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { timingSafeEqual } from "node:crypto";
import type { NextFunction, Request, Response } from "express";
import { logger } from "@plane/logger";
import { env } from "@/env";

/** Values that ship in Plane's example env files, so anyone could know them. */
const PUBLISHED_SECRETS = new Set(["secret-key", "change-this-key-on-deployment"]);
const MIN_SECRET_LENGTH = 32;

/** Whether a shared secret is fit to guard an internal route. Mirrors `plane.typeb.live` in the API. */
export const isStrongSecret = (secret: string | undefined): secret is string =>
  !!secret && secret.length >= MIN_SECRET_LENGTH && !PUBLISHED_SECRETS.has(secret);

const secretsMatch = (given: string, expected: string) => {
  const a = Buffer.from(given);
  const b = Buffer.from(expected);
  return a.length === b.length && timingSafeEqual(a, b);
};

/**
 * Allows a request only if it carries LIVE_SERVER_SECRET_KEY in the `live-server-secret-key` header, and only while
 * that secret is strong. Plane's own `requireSecretKey` accepts any value, including the published defaults.
 */
export const requireStrongSecretKey = (req: Request, res: Response, next: NextFunction): void => {
  const expected = env.LIVE_SERVER_SECRET_KEY;
  if (!isStrongSecret(expected)) {
    res.status(503).json({
      error: `Disabled: set LIVE_SERVER_SECRET_KEY to a random value of at least ${MIN_SECRET_LENGTH} characters.`,
    });
    return;
  }
  const given = req.headers["live-server-secret-key"];
  if (typeof given !== "string" || !secretsMatch(given, expected)) {
    logger.warn(`TYPEB: rejected a request to ${req.path} without the live server secret`);
    res.status(401).json({ error: "Unauthorized" });
    return;
  }
  next();
};
