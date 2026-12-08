/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B (see TYPEB_CHANGES.md): project settings > Time tracking. Admins turn time tracking on or off; admins and
// members see the project's logged time and export it as a timesheet.

import { observer } from "mobx-react";
// plane imports
import { Breadcrumbs } from "@plane/blocks/breadcrumb";
import { EUserPermissions, EUserPermissionsLevel, PROJECT_SETTINGS } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
// components
import { NotAuthorizedView } from "@/components/auth-screens/not-authorized-view";
import { BreadcrumbLink } from "@/components/common/breadcrumb-link";
import { PageHead } from "@/components/core/page-title";
import { SettingsContentWrapper } from "@/components/settings/content-wrapper";
import { SettingsHeading } from "@/components/settings/heading";
import { SettingsPageHeader } from "@/components/settings/page-header";
import { ProjectSettingsFeatureControlItem } from "@/components/settings/project/content/feature-control-item";
import { PROJECT_SETTINGS_ICONS } from "@/components/settings/project/sidebar/item-icon";
import { ProjectTimeSummary } from "@/components/typeb/time-tracking";
// hooks
import { useProject } from "@/hooks/store/use-project";
import { useUserPermissions } from "@/hooks/store/user";
// local imports
import type { Route } from "./+types/project-time-tracking";

const TimeTrackingSettingsHeader = observer(function TimeTrackingSettingsHeader() {
  const { t } = useTranslation();
  const settingsDetails = PROJECT_SETTINGS.features_time_tracking;
  const Icon = PROJECT_SETTINGS_ICONS.features_time_tracking;

  // No wrapper around the breadcrumbs, unlike upstream's settings headers: the header's left item already lays its
  // children out in a row with the same gap.
  return (
    <SettingsPageHeader
      leftItem={
        <Breadcrumbs>
          <Breadcrumbs.Item
            component={
              <BreadcrumbLink label={t(settingsDetails.i18n_label)} icon={<Icon className="size-4 text-tertiary" />} />
            }
          />
        </Breadcrumbs>
      }
    />
  );
});

function TimeTrackingSettingsPage({ params }: Route.ComponentProps) {
  const { workspaceSlug, projectId } = params;
  // store hooks
  const { workspaceUserInfo, allowPermissions } = useUserPermissions();
  const { currentProjectDetails } = useProject();
  const { t } = useTranslation();
  // derived values
  const pageTitle = currentProjectDetails?.name
    ? `${currentProjectDetails.name} settings - ${t("project_settings.features.time_tracking.short_title")}`
    : undefined;
  const isAdmin = allowPermissions([EUserPermissions.ADMIN], EUserPermissionsLevel.PROJECT);
  const canView = allowPermissions([EUserPermissions.ADMIN, EUserPermissions.MEMBER], EUserPermissionsLevel.PROJECT);
  const isEnabled = !!currentProjectDetails?.is_time_tracking_enabled;

  if (workspaceUserInfo && !canView) {
    return <NotAuthorizedView section="settings" isProjectView className="h-auto" />;
  }

  return (
    <SettingsContentWrapper header={<TimeTrackingSettingsHeader />}>
      <PageHead title={pageTitle} />
      <section className="w-full">
        <SettingsHeading
          title={t("project_settings.features.time_tracking.title")}
          description={t("project_settings.features.time_tracking.description")}
        />
        <div className="mt-7">
          <ProjectSettingsFeatureControlItem
            title={t("project_settings.features.time_tracking.toggle_title")}
            description={t("project_settings.features.time_tracking.toggle_description")}
            featureProperty="is_time_tracking_enabled"
            projectId={projectId}
            value={isEnabled}
            workspaceSlug={workspaceSlug}
            disabled={!isAdmin}
          />
        </div>
      </section>
      {isEnabled ? (
        <section className="mt-10 flex w-full flex-col gap-4">
          <SettingsHeading
            title={t("work_logs.summary.title")}
            description={t("work_logs.summary.description")}
            variant="h5"
          />
          <ProjectTimeSummary workspaceSlug={workspaceSlug} projectId={projectId} />
        </section>
      ) : (
        <p className="mt-6 text-body-xs-regular text-tertiary">{t("work_logs.summary.off")}</p>
      )}
    </SettingsContentWrapper>
  );
}

export default observer(TimeTrackingSettingsPage);
