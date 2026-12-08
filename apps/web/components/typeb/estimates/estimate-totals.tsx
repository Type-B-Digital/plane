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

/**
 * Whether the project estimates in time, so that its cycle and module estimate totals are minutes. It looks up that
 * project's estimate, not the one of the project in the URL: the workspace's Active cycles page has none, and loads the
 * workspace's estimates instead.
 */
export const useIsTimeEstimate = (projectId: string | undefined): boolean => {
  const { currentActiveEstimateIdByProjectId, estimateById } = useProjectEstimates();
  const estimateId = projectId ? currentActiveEstimateIdByProjectId(projectId) : undefined;
  return Boolean(estimateId && estimateById(estimateId)?.type === EEstimateSystem.TIME);
};
