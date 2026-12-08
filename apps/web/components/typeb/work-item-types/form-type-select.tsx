/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: work item types (see TYPEB_CHANGES.md). The type picker of the work item create and edit modal.

import { useEffect } from "react";
import { observer } from "mobx-react";
import type { Control } from "react-hook-form";
import { Controller, useFormContext, useWatch } from "react-hook-form";
import type { TIssue } from "@plane/types";
// local imports
import { useIsWorkItemTypesEnabled, useWorkItemTypes } from "./hooks";
import { WorkItemTypeLogo } from "./type-icon";
import { WorkItemTypeSelect } from "./type-select";

type Props = {
  control: Control<TIssue>;
  projectId: string | null | undefined;
  disabled?: boolean;
  handleFormChange: () => void;
};

export const WorkItemTypeFormSelect = observer(function WorkItemTypeFormSelect(props: Props) {
  const { control, projectId, disabled = false, handleFormChange } = props;
  const { setValue } = useFormContext<TIssue>();
  const value = useWatch({ control, name: "type_id" });
  const typesOn = useIsWorkItemTypesEnabled(projectId);
  const { getProjectTypes, getDefaultType, getTypeById } = useWorkItemTypes();
  const projectTypeIds = getProjectTypes(projectId).map((type) => type.id);
  const defaultTypeId = getDefaultType(projectId)?.id;
  // The epic modal sets the epic type, which stays: an epic isn't made a work item from here.
  const epicType = getTypeById(value)?.is_epic ? getTypeById(value) : undefined;

  // Keep the form's type one of the project's: its default when none is picked or the project changed, none where
  // the project has types off. In this component rather than the field, so it runs after the field registers.
  useEffect(() => {
    if (!projectId || epicType) return;
    if (!typesOn) {
      if (value) setValue("type_id", null);
      return;
    }
    if ((!value || !projectTypeIds.includes(value)) && defaultTypeId) setValue("type_id", defaultTypeId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, typesOn, value, defaultTypeId, projectTypeIds.join()]);

  if (epicType) {
    return (
      <span className="flex h-7 items-center gap-1.5 rounded-md border border-subtle px-2 text-body-xs-medium text-secondary">
        <WorkItemTypeLogo logo={epicType.logo_props} size={14} />
        {epicType.name}
      </span>
    );
  }
  if (!projectId || !typesOn) return null;

  return (
    <Controller
      control={control}
      name="type_id"
      render={({ field: { value: typeId, onChange } }) => (
        <WorkItemTypeSelect
          projectId={projectId}
          value={typeId}
          onChange={(nextTypeId) => {
            onChange(nextTypeId);
            handleFormChange();
          }}
          variant="pill-md"
          disabled={disabled}
        />
      )}
    />
  );
});
