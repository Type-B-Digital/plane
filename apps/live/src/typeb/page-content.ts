/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { URLSearchParams } from "node:url";
import type { Hocuspocus } from "@hocuspocus/server";
import * as Y from "yjs";
// plane imports
import {
  getAllDocumentFormatsFromDocumentEditorBinaryData,
  getBinaryDataFromDocumentEditorHTMLString,
} from "@plane/editor/server";
import { logger } from "@plane/logger";
import type { TDocumentPayload } from "@plane/types";
// local imports
import type { TypeBApiWriteContext } from "./context";
import type { TPreloadedPage } from "./preloaded-page-service";
import { PreloadedPageService } from "./preloaded-page-service";

/** How long a document opened for an API write stays loaded once the result is returned. */
export const API_WRITE_HOLD_MS = 10_000;

export type TPageContentChange = {
  descriptionHTML?: string;
  name?: string;
};

export type TApplyPageContentChangeParams = {
  pageId: string;
  workspaceSlug: string;
  projectId: string;
  userId: string;
  /** The page as stored in the database, used if the document isn't already loaded. */
  current: TPreloadedPage;
  change: TPageContentChange;
  holdMs?: number;
};

// The class openDirectConnection returns; the package's exported `DirectConnection` is a narrower interface.
type TDirectConnection = Awaited<ReturnType<Hocuspocus["openDirectConnection"]>>;

type TContentNode = Y.XmlElement | Y.XmlText;

// Editor documents hold only elements and text; hooks are a Yjs feature ProseMirror documents don't use.
const isContentNode = (node: TContentNode | Y.XmlHook): node is TContentNode => !(node instanceof Y.XmlHook);

/**
 * Copies a node and everything inside it, ready to insert into another document.
 *
 * Yjs's own `XmlElement.clone()` keeps only attributes whose value is a string. The editor stores others as numbers,
 * booleans or arrays (a heading's level, a task's checked state, a list's start number, a table cell's span), so with
 * it every heading an API write sent became a level 1 heading and every task unchecked.
 */
const copyNode = (node: TContentNode): TContentNode => {
  if (node instanceof Y.XmlText) return node.clone();
  const copy = new Y.XmlElement(node.nodeName);
  // Yjs's typings call every attribute value a string. At runtime each value keeps the type the editor stored, and
  // setAttribute stores it as it is.
  for (const [key, value] of Object.entries(node.getAttributes())) {
    if (value !== undefined) copy.setAttribute(key, value);
  }
  copy.insert(0, node.toArray().filter(isContentNode).map(copyNode));
  return copy;
};

const copyFragment = (from: Y.XmlFragment, to: Y.XmlFragment) => {
  to.delete(0, to.length);
  to.insert(0, from.toArray().filter(isContentNode).map(copyNode));
};

/**
 * Replaces the body and/or title of a page document in one transaction.
 *
 * The new content is written as edits to the document's existing history: the old nodes are deleted and new ones
 * inserted. A fresh document built from the HTML would have no shared history, so any copy still holding the old
 * state (an open editor, a browser's offline cache) would merge both versions and show the content twice.
 */
export const replacePageContent = (document: Y.Doc, change: TPageContentChange) => {
  const source = new Y.Doc();
  try {
    Y.applyUpdate(source, getBinaryDataFromDocumentEditorHTMLString(change.descriptionHTML ?? "<p></p>", change.name));
    document.transact(() => {
      if (change.descriptionHTML !== undefined) {
        copyFragment(source.getXmlFragment("default"), document.getXmlFragment("default"));
      }
      if (change.name !== undefined) {
        copyFragment(source.getXmlFragment("title"), document.getXmlFragment("title"));
      }
    });
  } finally {
    source.destroy();
  }
};

/** Closes an API write's connection without saving: the API saves the result itself. */
const releaseConnection = async (hocuspocus: Hocuspocus, connection: TDirectConnection) => {
  const document = connection.document;
  if (!document) return;
  connection.document = null;
  document.removeDirectConnection();
  if (document.getConnectionsCount() > 0 || !hocuspocus.shouldUnloadDocument(document)) return;
  await hocuspocus.hooks("onDisconnect", {
    instance: hocuspocus,
    clientsCount: 0,
    context: connection.context,
    document,
    socketId: "server",
    documentName: document.name,
    requestHeaders: {},
    requestParameters: new URLSearchParams(),
  });
  await hocuspocus.unloadDocument(document);
};

/**
 * Applies an API write to a page's document and returns the result for the API to save.
 *
 * If an editor has the page open, the change goes into that in-memory document, so open editors receive it and
 * their next save keeps it. Otherwise the document is loaded from the stored content the API sent. Either way it
 * stays loaded for a short while, so an editor that opens the page before the API has saved still gets the change.
 * The change itself never triggers a save from here: pending saves of editors' changes run as usual.
 */
export const applyPageContentChange = async (
  hocuspocus: Hocuspocus,
  {
    pageId,
    workspaceSlug,
    projectId,
    userId,
    current,
    change,
    holdMs = API_WRITE_HOLD_MS,
  }: TApplyPageContentChangeParams
): Promise<TDocumentPayload> => {
  const context: TypeBApiWriteContext = {
    documentType: "project_page",
    workspaceSlug,
    projectId,
    userId,
    cookie: "",
    typebPageService: new PreloadedPageService(current),
  };
  const connection = await hocuspocus.openDirectConnection(pageId, context);
  try {
    const document = connection.document;
    if (!document) throw new Error("The page document closed before the change was applied.");
    replacePageContent(document, change);
    const { contentBinaryEncoded, contentHTML, contentJSON } = getAllDocumentFormatsFromDocumentEditorBinaryData(
      Y.encodeStateAsUpdate(document),
      false
    );
    return {
      description_binary: contentBinaryEncoded,
      description_html: contentHTML,
      description_json: contentJSON,
    };
  } finally {
    const timer = setTimeout(() => {
      releaseConnection(hocuspocus, connection).catch((error: unknown) => {
        logger.error(`TYPEB: failed to release the API write connection for page ${pageId}`, error);
      });
    }, holdMs);
    timer.unref();
  }
};
