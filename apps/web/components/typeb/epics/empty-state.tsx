/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: epics (see TYPEB_CHANGES.md). A project's Epics page with no epics yet.

import { useState } from "react";
import { observer } from "mobx-react";
import { useParams } from "next/navigation";
import { EUserPermissionsLevel } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import { EmptyStateDetailed } from "@plane/blocks/empty-state";
import { EUserProjectRoles } from "@plane/types";
// components
import { CreateUpdateEpicModal } from "@/components/epic-modal";
// hooks
import { useUserPermissions } from "@/hooks/store/user";
// local imports
import { areEpicsEnabled } from "./hooks";

export const EpicsEmptyState = observer(function EpicsEmptyState() {
  const { projectId } = useParams();
  const { t } = useTranslation();
  const { allowPermissions } = useUserPermissions();
  const [isModalOpen, setIsModalOpen] = useState(false);
  const epicsOn = areEpicsEnabled(projectId?.toString());
  const canCreate =
    epicsOn && allowPermissions([EUserProjectRoles.ADMIN, EUserProjectRoles.MEMBER], EUserPermissionsLevel.PROJECT);

  return (
    <div className="relative h-full w-full overflow-y-auto">
      <EmptyStateDetailed
        assetKey="work-item"
        title={t("project_empty_state.epics.title")}
        description={epicsOn ? t("project_empty_state.epics.description") : t("epic.typeb.off")}
        actions={[
          {
            label: t("project_empty_state.epics.cta_primary"),
            onClick: () => setIsModalOpen(true),
            disabled: !canCreate,
            variant: "primary",
          },
        ]}
      />
      <CreateUpdateEpicModal isOpen={isModalOpen} onClose={() => setIsModalOpen(false)} />
    </div>
  );
});
