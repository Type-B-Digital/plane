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
  // The epic modal sets the epic type, which stays: an epic isn't made a work item from here.
  const epicType = currentType?.is_epic ? currentType : undefined;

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
    if (!projectId || epicType) return;
    if (isExisting) {
      if (!value && typesOn && defaultTypeId) setValue("type_id", defaultTypeId);
      return;
    }
    if (value && !currentType && slug) {
      // Not in the store (an epic type, say, in a project with types off): wait for the project's types to load, then
      // decide.
      const settleUnknownType = async () => {
        await workItemTypes.fetchProjectTypes(slug, projectId);
        if (getValues("type_id") !== value || workItemTypes.getTypeById(value)) return;
        setValue("type_id", typesOn ? (workItemTypes.getDefaultType(projectId)?.id ?? null) : null);
      };
      void settleUnknownType();
      return;
    }
    if (!typesOn) {
      if (value) setValue("type_id", null);
      return;
    }
    if (!isUsable && defaultTypeId && value !== defaultTypeId) setValue("type_id", defaultTypeId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, isExisting, typesOn, value, Boolean(currentType), Boolean(epicType), isUsable, defaultTypeId]);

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
