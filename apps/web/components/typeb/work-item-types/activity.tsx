/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: work item types (see TYPEB_CHANGES.md). A type change in a work item's activity, worded like the activity
// rows next to it.

import { observer } from "mobx-react";
// components
import { IssueActivityBlockComponent } from "@/components/issues/issue-detail/issue-activity/activity/actions";
// hooks
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
// local imports
import { useWorkItemTypes } from "./hooks";
import { WorkItemTypeLogo } from "./type-icon";

type Props = { activityId: string; ends: "top" | "bottom" | undefined };

export const WorkItemTypeActivity = observer(function WorkItemTypeActivity(props: Props) {
  const { activityId, ends } = props;
  const {
    activity: { getActivityById },
  } = useIssueDetail();
  const { getTypeById } = useWorkItemTypes();
  const activity = getActivityById(activityId);

  if (!activity) return null;
  const newType = getTypeById(activity.new_identifier);

  return (
    <IssueActivityBlockComponent
      icon={<WorkItemTypeLogo logo={newType?.logo_props} size={16} />}
      activityId={activityId}
      ends={ends}
    >
      <>
        changed the work item type
        {activity.old_value ? (
          <>
            {" "}
            from <span className="font-medium text-primary">{activity.old_value}</span>
          </>
        ) : null}{" "}
        to <span className="font-medium text-primary">{activity.new_value}</span>.
      </>
    </IssueActivityBlockComponent>
  );
});
