/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: work item types (see TYPEB_CHANGES.md). The type picker of the work item create and edit modal.

import { useEffect } from "react";
import { observer } from "mobx-react";
import { useParams } from "next/navigation";
import type { Control } from "react-hook-form";
import { Controller, useFormContext, useWatch } from "react-hook-form";
import type { TIssue } from "@plane/types";
// local imports
import { useIsWorkItemTypesEnabled, useWorkItemTypes } from "./hooks";
import { WorkItemTypeSelect } from "./type-select";

type Props = {
  control: Control<TIssue>;
  projectId: string | null | undefined;
  disabled?: boolean;
  handleFormChange: () => void;
};

export const WorkItemTypeFormSelect = observer(function WorkItemTypeFormSelect(props: Props) {
  const { control, projectId, disabled = false, handleFormChange } = props;
  const { workspaceSlug } = useParams();
  const slug = workspaceSlug?.toString();
  const { setValue, getValues } = useFormContext<TIssue>();
  const value = useWatch({ control, name: "type_id" });
  // Editing a work item (it has an id) rather than making one: it keeps the type it has.
  const isExisting = Boolean(useWatch({ control, name: "id" }));
  const typesOn = useIsWorkItemTypesEnabled(projectId);
  const workItemTypes = useWorkItemTypes();
  const currentType = workItemTypes.getTypeById(value);
  const defaultTypeId = workItemTypes.getDefaultType(projectId)?.id;
  // Usable for a new work item: an active type of this project.
  const isUsable = Boolean(projectId && currentType?.is_active && currentType.project_ids.includes(projectId));

  // Someone may have added or changed a type since the store loaded them: reload the project's types as the modal
  // opens for it.
  useEffect(() => {
    if (slug && projectId) void workItemTypes.fetchProjectTypes(slug, projectId, true);
  }, [slug, projectId, workItemTypes]);

  // The form's type. A work item being edited keeps its own, even one this browser doesn't know (yet), and only gets
  // the default where it has none. A new one gets the default in place of none, another project's type (the project
  // changed) or a deactivated one (a copy of a work item that has it); none where the project has types off. In this
  // component rather than the field, so it runs after the field registers.
  useEffect(() => {
    if (!projectId) return;
    if (isExisting) {
      if (!value && typesOn && defaultTypeId) setValue("type_id", defaultTypeId);
      return;
    }
    if (!typesOn) {
      if (value) setValue("type_id", null);
      return;
    }
    if (value && !currentType && slug) {
      // Not in the store: wait for the project's types to load, then decide.
      const settleUnknownType = async () => {
        await workItemTypes.fetchProjectTypes(slug, projectId);
        if (getValues("type_id") !== value || workItemTypes.getTypeById(value)) return;
        const nextTypeId = workItemTypes.getDefaultType(projectId)?.id;
        if (nextTypeId) setValue("type_id", nextTypeId);
      };
      void settleUnknownType();
      return;
    }
    if (!isUsable && defaultTypeId && value !== defaultTypeId) setValue("type_id", defaultTypeId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, isExisting, typesOn, value, Boolean(currentType), isUsable, defaultTypeId]);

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
