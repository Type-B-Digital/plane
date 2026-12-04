/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { randomUUID } from "node:crypto";
import { once } from "node:events";
import type { Server } from "node:http";
import type { AddressInfo } from "node:net";
import { Hocuspocus } from "@hocuspocus/server";
import express from "express";
import type { NextFunction, Request, Response } from "express";
import * as Y from "yjs";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";

vi.hoisted(() => {
  process.env.API_BASE_URL ??= "http://api.test";
  process.env.LIVE_SERVER_SECRET_KEY = "a-strong-test-secret-that-is-long-enough";
});
vi.mock("@/redis", () => ({ redisManager: { getClient: () => null } }));

import { registerController } from "@plane/decorators";
import {
  getAllDocumentFormatsFromDocumentEditorBinaryData,
  getBinaryDataFromDocumentEditorHTMLString,
} from "@plane/editor/server";
import { env } from "@/env";
import { Database } from "@/extensions/database";
import { TitleSyncExtension } from "@/extensions/title-sync";
import type { TypeBApiWriteContext } from "@/typeb/context";
import { applyPageContentChange, replacePageContent } from "@/typeb/page-content";
import { PAGE_CONTENT_MEDIA_TYPE, TypeBPageContentController } from "@/typeb/page-content.controller";
import { PreloadedPageService } from "@/typeb/preloaded-page-service";
import { isStrongSecret, requireStrongSecretKey } from "@/typeb/secret";

const docFrom = (html: string, title?: string) => {
  const doc = new Y.Doc();
  Y.applyUpdate(doc, getBinaryDataFromDocumentEditorHTMLString(html, title));
  return doc;
};

const formatsOf = (doc: Y.Doc) => getAllDocumentFormatsFromDocumentEditorBinaryData(Y.encodeStateAsUpdate(doc), true);

const page = (html: string, name: string, withBinary = true) => ({
  binary: withBinary ? getBinaryDataFromDocumentEditorHTMLString(html, name) : new Uint8Array(),
  html,
  name,
});

describe("replacePageContent", () => {
  it("replaces the body as edits, so an old copy merges to the new content only", () => {
    const doc = docFrom("<p>Old body</p>", "Title");
    const staleCopy = docFrom("<p>unused</p>");
    Y.applyUpdate(staleCopy, Y.encodeStateAsUpdate(doc));

    replacePageContent(doc, { descriptionHTML: "<p>New body</p>" });
    Y.applyUpdate(staleCopy, Y.encodeStateAsUpdate(doc));

    const { contentHTML, titleHTML } = formatsOf(staleCopy);
    expect(contentHTML).toContain("New body");
    expect(contentHTML).not.toContain("Old body");
    expect(titleHTML).toBe("Title");
  });

  it("would duplicate content if the new state were built from scratch", () => {
    const staleCopy = docFrom("<p>Old body</p>");
    Y.applyUpdate(staleCopy, Y.encodeStateAsUpdate(docFrom("<p>New body</p>")));

    const { contentHTML } = formatsOf(staleCopy);
    expect(contentHTML).toContain("Old body");
    expect(contentHTML).toContain("New body");
  });

  it("keeps attributes that aren't strings: heading levels, checked tasks, list starts and cell spans", () => {
    const html =
      "<h2>Heading two</h2><h3>Heading three</h3>" +
      '<ul data-type="taskList"><li data-type="taskItem" data-checked="true"><p>Done</p></li>' +
      '<li data-type="taskItem" data-checked="false"><p>To do</p></li></ul>' +
      '<ol start="3"><li><p>Third</p></li></ol>' +
      '<table><tbody><tr><td colspan="2"><p>Wide</p></td></tr></tbody></table>';
    const doc = docFrom("<p>Old body</p>", "Title");

    replacePageContent(doc, { descriptionHTML: html });

    const { contentHTML } = formatsOf(doc);
    expect(contentHTML).toMatch(/<h2[^>]*>Heading two<\/h2><h3[^>]*>Heading three<\/h3>/);
    expect(contentHTML).toMatch(/data-checked="true"[^]*Done[^]*data-checked="false"[^]*To do/);
    expect(contentHTML).toMatch(/<ol[^>]* start="3"/);
    expect(contentHTML).toMatch(/<td[^>]* colspan="2"/);
    // The same as converting the HTML directly: nothing else is lost either.
    expect(contentHTML).toBe(formatsOf(docFrom(html)).contentHTML);
  });

  it("changes only the title when only a name is given", () => {
    const doc = docFrom("<p>Body</p>", "Old title");
    replacePageContent(doc, { name: "New title" });

    const { contentHTML, titleHTML } = formatsOf(doc);
    expect(contentHTML).toContain("Body");
    expect(titleHTML).toBe("New title");
  });
});

describe("applyPageContentChange", () => {
  const servers: Hocuspocus[] = [];
  const newServer = () => {
    const server = new Hocuspocus({ extensions: [new Database(), new TitleSyncExtension()] });
    servers.push(server);
    return server;
  };
  const base = { workspaceSlug: "ws", projectId: randomUUID(), userId: randomUUID(), holdMs: 20 };

  afterEach(async () => {
    const finished = servers.splice(0);
    await vi.waitFor(() => expect(finished.every((server) => server.documents.size === 0)).toBe(true));
  });

  it("loads a closed page from the content the API sent, holds it briefly, then unloads it", async () => {
    const server = newServer();
    const pageId = randomUUID();

    const result = await applyPageContentChange(server, {
      ...base,
      pageId,
      current: page("<p>Stored body</p>", "Stored title"),
      change: { descriptionHTML: "<h2>From the API</h2>" },
    });

    expect(result.description_html).toContain("From the API");
    expect(result.description_html).not.toContain("Stored body");
    const saved = docFrom("<p></p>");
    Y.applyUpdate(saved, Buffer.from(result.description_binary, "base64"));
    expect(formatsOf(saved).titleHTML).toBe("Stored title");
    expect(server.documents.has(pageId)).toBe(true);
  });

  it("builds the document from the stored HTML when the page has no binary yet", async () => {
    const server = newServer();

    const result = await applyPageContentChange(server, {
      ...base,
      pageId: randomUUID(),
      current: page("<p>Created through the API</p>", "Fresh", false),
      change: { name: "Renamed" },
    });

    const saved = docFrom("<p></p>");
    Y.applyUpdate(saved, Buffer.from(result.description_binary, "base64"));
    expect(formatsOf(saved).contentHTML).toContain("Created through the API");
    expect(formatsOf(saved).titleHTML).toBe("Renamed");
  });

  it("writes into the open document, keeping an editor's unsaved change", async () => {
    const server = newServer();
    const pageId = randomUUID();
    const stored = page("<p>Stored body</p>", "Stored title");
    const editorContext: TypeBApiWriteContext = {
      ...base,
      documentType: "project_page",
      cookie: "",
      typebPageService: new PreloadedPageService(stored),
    };
    const editor = await server.openDirectConnection(pageId, editorContext);
    const unsaved = editor.document!.getXmlFragment("default");
    const paragraph = new Y.XmlElement("paragraph");
    paragraph.insert(0, [new Y.XmlText("Unsaved edit")]);
    unsaved.insert(unsaved.length, [paragraph]);

    const result = await applyPageContentChange(server, {
      ...base,
      pageId,
      current: stored,
      change: { name: "Renamed by the API" },
    });

    expect(result.description_html).toContain("Unsaved edit");
    expect(formatsOf(editor.document!).titleHTML).toBe("Renamed by the API");
    await editor.disconnect();
  });
});

describe("POST /live/typeb/pages/:pageId/content", () => {
  let server: Server | undefined;
  let baseUrl = "";
  const hocuspocus = new Hocuspocus({ extensions: [new Database(), new TitleSyncExtension()] });

  beforeAll(async () => {
    // The same parsers as the live server, so the route's own body parser is exercised as in production.
    const app = express();
    app.use(express.json());
    const router = express.Router();
    registerController(router, TypeBPageContentController, [hocuspocus]);
    app.use("/live", router);
    server = app.listen(0);
    await once(server, "listening");
    baseUrl = `http://127.0.0.1:${(server.address() as AddressInfo).port}/live/typeb/pages`;
  });

  afterAll(() => {
    server?.close();
  });

  const send = (pageId: string, body: unknown, headers: Record<string, string> = {}) =>
    fetch(`${baseUrl}/${pageId}/content/`, {
      method: "POST",
      headers: {
        "Content-Type": PAGE_CONTENT_MEDIA_TYPE,
        "live-server-secret-key": env.LIVE_SERVER_SECRET_KEY,
        ...headers,
      },
      body: JSON.stringify(body),
    });

  const request = (html: string) => ({
    workspace_slug: "ws",
    project_id: randomUUID(),
    user_id: randomUUID(),
    current: {
      description_binary: Buffer.from(getBinaryDataFromDocumentEditorHTMLString("<p>Old</p>", "T")).toString("base64"),
      description_html: "<p>Old</p>",
      name: "T",
    },
    description_html: html,
  });

  it("applies a write larger than the server-wide JSON limit", async () => {
    const html = `<p>${"x".repeat(200_000)}</p>`;
    const response = await send(randomUUID(), request(html));

    expect(response.status).toBe(200);
    const body = (await response.json()) as { description_html: string };
    expect(body.description_html).toContain("xxxx");
    expect(body.description_html).not.toContain("Old");
  });

  it("rejects a missing secret before reading the body, and invalid requests", async () => {
    expect((await send(randomUUID(), request("<p>x</p>"), { "live-server-secret-key": "" })).status).toBe(401);
    expect((await send("not-a-uuid", request("<p>x</p>"))).status).toBe(400);
    const { description_html: _ignored, ...withoutChange } = request("<p>x</p>");
    expect((await send(randomUUID(), withoutChange)).status).toBe(400);
  });
});

describe("requireStrongSecretKey", () => {
  const run = (secret?: string) => {
    const res = { status: vi.fn().mockReturnThis(), json: vi.fn().mockReturnThis() };
    const next = vi.fn() as unknown as NextFunction;
    const req = { headers: secret ? { "live-server-secret-key": secret } : {}, path: "/x" } as unknown as Request;
    requireStrongSecretKey(req, res as unknown as Response, next);
    return { res, next };
  };

  it("rejects short and published secrets", () => {
    expect(isStrongSecret("change-this-key-on-deployment")).toBe(false);
    expect(isStrongSecret("secret-key")).toBe(false);
    expect(isStrongSecret("short")).toBe(false);
    expect(isStrongSecret(undefined)).toBe(false);
    expect(isStrongSecret("a-strong-test-secret-that-is-long-enough")).toBe(true);
  });

  it("allows only the configured secret", () => {
    expect(run(env.LIVE_SERVER_SECRET_KEY).next).toHaveBeenCalled();
    expect(run("a-different-secret-that-is-also-long").res.status).toHaveBeenCalledWith(401);
    expect(run().res.status).toHaveBeenCalledWith(401);
  });

  it("is disabled while the configured secret is weak", () => {
    const configured = env.LIVE_SERVER_SECRET_KEY;
    env.LIVE_SERVER_SECRET_KEY = "change-this-key-on-deployment";
    try {
      const { res, next } = run("change-this-key-on-deployment");
      expect(res.status).toHaveBeenCalledWith(503);
      expect(next).not.toHaveBeenCalled();
    } finally {
      env.LIVE_SERVER_SECRET_KEY = configured;
    }
  });
});
