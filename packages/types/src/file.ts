/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { EFileAssetType } from "./enums";

export type TFileMetaDataLite = {
  name: string;
  // file size in bytes
  size: number;
  type: string;
};

export type TFileEntityInfo = {
  entity_identifier: string;
  entity_type: EFileAssetType;
};

export type TFileMetaData = TFileMetaDataLite & TFileEntityInfo;

// presigned POST form: the default upload
export type TFilePostUploadData = {
  url: string;
  method?: "POST";
  fields: {
    "Content-Type": string;
    key: string;
    "x-amz-algorithm": string;
    "x-amz-credential": string;
    "x-amz-date": string;
    policy: string;
    "x-amz-signature": string;
  };
};

// presigned PUT, when the server runs with AWS_S3_UPLOAD_METHOD=PUT (e.g. Cloudflare R2);
// the headers are signed and must be sent unchanged
export type TFilePutUploadData = {
  url: string;
  method: "PUT";
  headers: Record<string, string>;
};

export type TFileSignedURLResponse = {
  asset_id: string;
  asset_url: string;
  upload_data: TFilePostUploadData | TFilePutUploadData;
};

// what the upload service sends to the signed URL: a form for POST, the raw file for PUT
export type TFileUploadPayload = FormData | { method: "PUT"; file: File; headers: Record<string, string> };

export type TDuplicateAssetData = {
  entity_id: string;
  entity_type: EFileAssetType;
  project_id?: string;
  asset_ids: string[];
};

export type TDuplicateAssetResponse = Record<string, string>; // asset_id -> new_asset_id
