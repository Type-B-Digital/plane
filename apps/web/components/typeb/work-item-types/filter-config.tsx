/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: work item types (see TYPEB_CHANGES.md). The "Work item type" filter of the work item lists' filter bar.

import { useMemo } from "react";
import type { TWorkItemType } from "@plane/services";
import type { TFilterProperty } from "@plane/types";
import { COLLECTION_OPERATOR, EQUALITY_OPERATOR } from "@plane/types";
import type { IFilterIconConfig, TCreateFilterConfig, TCreateFilterConfigParams } from "@plane/utils";
import { createFilterConfig, createOperatorConfigEntry, getMultiSelectConfig } from "@plane/utils";
// local imports
import { useIsWorkItemTypesEnabled, useWorkItemTypes } from "./hooks";
import { WorkItemTypeLogo } from "./type-icon";

export type TCreateWorkItemTypeFilterParams = TCreateFilterConfigParams &
  IFilterIconConfig<TWorkItemType> & {
    workItemTypes: TWorkItemType[];
  };

const getWorkItemTypeMultiSelectConfig = (params: TCreateWorkItemTypeFilterParams) =>
  getMultiSelectConfig<TWorkItemType, string, TWorkItemType>(
    {
      items: params.workItemTypes,
      getId: (type) => type.id,
      getLabel: (type) => type.name,
      getValue: (type) => type.id,
      getIconData: (type) => type,
    },
    { singleValueOperator: EQUALITY_OPERATOR.EXACT, ...params },
    { getOptionIcon: (type) => <WorkItemTypeLogo logo={type.logo_props} size={14} /> }
  );

export const getWorkItemTypeFilterConfig =
  <P extends TFilterProperty>(key: P): TCreateFilterConfig<P, TCreateWorkItemTypeFilterParams> =>
  (params: TCreateWorkItemTypeFilterParams) =>
    createFilterConfig<P>({
      id: key,
      label: "Work item type",
      ...params,
      icon: params.filterIcon,
      supportedOperatorConfigsMap: new Map([
        createOperatorConfigEntry(COLLECTION_OPERATOR.IN, params, () => getWorkItemTypeMultiSelectConfig(params)),
      ]),
    });

type TUseWorkItemTypeFilterConfig<P extends TFilterProperty> = {
  key: P;
  projectId: string | undefined;
  isEnabled: boolean;
  label: string;
  filterIcon: TCreateWorkItemTypeFilterParams["filterIcon"];
  operatorConfigs: Pick<TCreateWorkItemTypeFilterParams, "allowedOperators">;
};

/** The type filter for a project's lists; off where the project has types off. Call it inside an observer. */
export const useWorkItemTypeFilterConfig = <P extends TFilterProperty>(props: TUseWorkItemTypeFilterConfig<P>) => {
  const { key, projectId, isEnabled, label, filterIcon, operatorConfigs } = props;
  const typesOn = useIsWorkItemTypesEnabled(projectId);
  const { getProjectTypes } = useWorkItemTypes();
  const workItemTypes = getProjectTypes(projectId).filter((type) => !type.is_epic);
  return useMemo(
    () =>
      getWorkItemTypeFilterConfig<P>(key)({
        label,
        isEnabled: isEnabled && typesOn && workItemTypes.length > 0,
        filterIcon,
        workItemTypes,
        ...operatorConfigs,
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [key, label, isEnabled, typesOn, workItemTypes.map((type) => `${type.id}:${type.name}`).join(), operatorConfigs]
  );
};
