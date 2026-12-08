/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: work item types (see TYPEB_CHANGES.md).

import { observer } from "mobx-react";
import { useParams } from "next/navigation";
import { Select } from "@plane/blocks/select";
import type { SelectVariant } from "@plane/blocks/select";
import { useTranslation } from "@plane/i18n";
import type { TWorkItemType } from "@plane/services";
// local imports
import { useWorkItemTypes } from "./hooks";
import { WorkItemTypeLogo } from "./type-icon";

type Props = {
  projectId: string;
  value: string | null | undefined;
  onChange: (typeId: string) => void;
  variant: SelectVariant;
  disabled?: boolean;
  className?: string;
  tabIndex?: number;
  /** Show the type's name in the trigger, not only its icon. */
  showLabel?: boolean;
};

/** Picks one of the project's active types. A work item's current type stays listed when it has been deactivated. */
export const WorkItemTypeSelect = observer(function WorkItemTypeSelect(props: Props) {
  const { projectId, value, onChange, variant, disabled = false, className, tabIndex, showLabel = true } = props;
  const { workspaceSlug } = useParams();
  const { t } = useTranslation();
  const { getSelectableTypes, getTypeById, fetchProjectTypes } = useWorkItemTypes();
  const options = getSelectableTypes(projectId, value);
  const selected = getTypeById(value) ?? null;
  const placeholder = t("issue.display.properties.issue_type");

  return (
    <Select<TWorkItemType>
      getValues={() => options}
      value={selected}
      onChange={(typeId) => {
        if (typeId && typeId !== value) onChange(typeId);
      }}
      // Offer the project's types as they are now, not as they were when the store loaded them.
      onOpenChange={(open) => {
        if (open && workspaceSlug) void fetchProjectTypes(workspaceSlug.toString(), projectId, true);
      }}
      disabled={disabled}
      placeholder={placeholder}
      showSearch={options.length > 7}
      pinSelected={false}
      getOptionValue={(option) => option.id}
      getOptionLabel={(option) => option.name}
      getOptionIcon={(option) => <WorkItemTypeLogo logo={option.logo_props} size={16} />}
    >
      <Select.Trigger<TWorkItemType>
        disabled={disabled}
        variant={variant}
        tabIndex={tabIndex}
        className={className}
        data-testid="work-item-type-select"
        prependIcon={(types) => <WorkItemTypeLogo logo={types[0]?.logo_props} size={14} />}
        label={(types) => types[0]?.name ?? placeholder}
        tooltip={{ heading: placeholder, emptyContent: t("common.none") }}
      >
        {(types) =>
          showLabel && <span className="min-w-0 grow truncate text-left">{types[0]?.name ?? placeholder}</span>
        }
      </Select.Trigger>
    </Select>
  );
});
