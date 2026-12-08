/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B (see TYPEB_CHANGES.md): the layout of a project's Epics page.

import { Outlet } from "react-router";
import { AppHeader } from "@/components/core/app-header";
import { ContentWrapper } from "@/components/core/content-wrapper";
import { EpicsHeader } from "@/components/typeb/epics/header";

export default function ProjectEpicsLayout() {
  return (
    <>
      <AppHeader header={<EpicsHeader />} />
      <ContentWrapper>
        <Outlet />
      </ContentWrapper>
    </>
  );
}
