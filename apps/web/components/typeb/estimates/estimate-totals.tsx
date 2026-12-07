/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { createContext, useContext } from "react";
// plane imports
import { EEstimateSystem } from "@plane/constants";
// hooks
import { useProjectEstimates } from "@/hooks/store/estimates";

type TEstimateTotalFormat = (value: number) => string;

// How the progress rows of a cycle or module show an estimate total. Unset, they show the number, as for points.
const EstimateTotalFormatContext = createContext<TEstimateTotalFormat | undefined>(undefined);

export const EstimateTotalFormatProvider = EstimateTotalFormatContext.Provider;

export const useEstimateTotalFormat = (): TEstimateTotalFormat | undefined => useContext(EstimateTotalFormatContext);

/** Whether the project estimates in time, so that its cycle and module estimate totals are minutes. */
export const useIsTimeEstimate = (projectId: string | undefined): boolean => {
  const { areEstimateEnabledByProjectId, currentActiveEstimateId, estimateById } = useProjectEstimates();
  if (!projectId || !areEstimateEnabledByProjectId(projectId) || !currentActiveEstimateId) return false;
  return estimateById(currentActiveEstimateId)?.type === EEstimateSystem.TIME;
};
