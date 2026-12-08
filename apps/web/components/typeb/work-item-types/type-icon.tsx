/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: work item types (see TYPEB_CHANGES.md).

import { WorkItemsOutline } from "@makeplane/propel/icons";
import { Logo } from "@plane/blocks/emoji-icon-picker";
import type { TWorkItemType } from "@plane/services";
import type { TLogoProps } from "@plane/types";
import { cn } from "@plane/utils";

type Props = {
  logo?: TWorkItemType["logo_props"] | null;
  /** Width and height in pixels. */
  size?: number;
  className?: string;
};

/** A work item type's icon: an icon on its background colour, or an emoji. A plain work item icon when it has none. */
export function WorkItemTypeLogo(props: Props) {
  const { logo, size = 16, className } = props;
  const logoProps = logo as TLogoProps | undefined;

  if (logoProps?.in_use === "icon" && logoProps.icon?.name) {
    const background = logoProps.icon.background_color;
    return (
      <span
        className={cn("grid shrink-0 place-items-center rounded-sm", className)}
        style={{ width: size, height: size, backgroundColor: background }}
      >
        <Logo
          logo={{ in_use: "icon", icon: { name: logoProps.icon.name, color: logoProps.icon.color } }}
          size={background ? Math.round(size * 0.7) : size}
          type="lucide"
        />
      </span>
    );
  }
  if (logoProps?.in_use === "emoji" && logoProps.emoji?.value) {
    return (
      <span className={cn("grid shrink-0 place-items-center", className)} style={{ width: size, height: size }}>
        <Logo logo={logoProps} size={size} />
      </span>
    );
  }
  return <WorkItemsOutline className={cn("shrink-0 text-tertiary", className)} style={{ width: size, height: size }} />;
}
