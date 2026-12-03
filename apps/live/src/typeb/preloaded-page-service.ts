/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TPage } from "@plane/types";
import { PageService } from "@/services/page/extended.service";

export type TPreloadedPage = {
  binary: Uint8Array;
  html: string;
  name: string;
};

/**
 * Type B: serves one page's stored content from memory, for loading a document during an API write.
 *
 * The API sends the page's stored content with the write, so loading the document never calls back into the API.
 * The API is waiting on the live server at that point, and with one API worker that call would never be answered.
 * Nothing is saved from here: the API saves the result of the write itself.
 */
export class PreloadedPageService extends PageService {
  protected basePath = "";
  private readonly page: TPreloadedPage;

  constructor(page: TPreloadedPage) {
    super();
    this.page = page;
  }

  override fetchDetails(pageId: string): Promise<TPage> {
    return Promise.resolve({ id: pageId, name: this.page.name, description_html: this.page.html } as TPage);
  }

  override fetchDescriptionBinary(_pageId: string): Promise<Buffer> {
    return Promise.resolve(Buffer.from(this.page.binary));
  }

  override updateDescriptionBinary(): Promise<void> {
    return Promise.resolve();
  }

  override updatePageProperties(): Promise<TPage> {
    return Promise.resolve({} as TPage);
  }
}
