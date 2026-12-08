/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: epics (see TYPEB_CHANGES.md). The header of a project's Epics page.

import { useState } from "react";
import { observer } from "mobx-react";
import { useParams } from "next/navigation";
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/elements/button";
import { EpicOutline } from "@makeplane/propel/icons";
import { EIssuesStoreType } from "@plane/types";
import { Breadcrumbs } from "@plane/blocks/breadcrumb";
import { Header } from "@plane/blocks/layout";
// components
import { CommonProjectBreadcrumbs } from "@/components/breadcrumbs/common";
import { useProjectCrumbProps } from "@/components/breadcrumbs/use-project-crumb-props";
import { BreadcrumbLink } from "@/components/common/breadcrumb-link";
import { CountChip } from "@/components/common/count-chip";
import { CreateUpdateEpicModal } from "@/components/epic-modal";
// hooks
import { useIssues } from "@/hooks/store/use-issues";
import { useProject } from "@/hooks/store/use-project";
import { useUserPermissions } from "@/hooks/store/user";
// local imports
import { areEpicsEnabled } from "./hooks";

export const EpicsHeader = observer(function EpicsHeader() {
  const { workspaceSlug, projectId } = useParams();
  const projectCrumb = useProjectCrumbProps(workspaceSlug?.toString(), projectId?.toString());
  const { t } = useTranslation();
  const { loader } = useProject();
  const { allowPermissions } = useUserPermissions();
  const {
    issues: { getGroupIssueCount },
  } = useIssues(EIssuesStoreType.EPIC);
  const [isModalOpen, setIsModalOpen] = useState(false);

  const epicCount = getGroupIssueCount(undefined, undefined, false);
  const canCreate =
    areEpicsEnabled(projectId?.toString()) &&
    allowPermissions([EUserPermissions.ADMIN, EUserPermissions.MEMBER], EUserPermissionsLevel.PROJECT);

  return (
    <Header>
      <Header.LeftItem>
        <div className="flex items-center gap-2.5">
          <Breadcrumbs isLoading={loader === "init-loader"} className="flex-grow-0">
            <CommonProjectBreadcrumbs
              workspaceSlug={workspaceSlug?.toString()}
              projectId={projectId?.toString()}
              {...projectCrumb}
            />
            <Breadcrumbs.Item
              component={
                <BreadcrumbLink
                  label={t("common.epics")}
                  href={`/${workspaceSlug}/projects/${projectId}/epics/`}
                  icon={<EpicOutline className="h-4 w-4 text-tertiary" />}
                  isLast
                />
              }
              isLast
            />
          </Breadcrumbs>
          {epicCount && epicCount > 0 ? <CountChip count={epicCount} /> : null}
        </div>
      </Header.LeftItem>
      <Header.RightItem>
        {canCreate && (
          <Button variant="primary" size="md" stretch="auto" type="button" onClick={() => setIsModalOpen(true)}>
            {t("epic.add.label")}
          </Button>
        )}
        <CreateUpdateEpicModal isOpen={isModalOpen} onClose={() => setIsModalOpen(false)} />
      </Header.RightItem>
    </Header>
  );
});
