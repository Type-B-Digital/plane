/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
// Type B: the work item type picker (see TYPEB_CHANGES.md)
import { WorkItemTypeSwitcher } from "@/components/typeb/work-item-types/type-switcher";

export type TIssueTypeSwitcherProps = {
  issueId: string;
  disabled: boolean;
};

export const IssueTypeSwitcher = observer(function IssueTypeSwitcher(props: TIssueTypeSwitcherProps) {
  return <WorkItemTypeSwitcher {...props} />;
});
