/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Type B: work item types (see TYPEB_CHANGES.md). Creating and editing a type: icon, name and description.

import type { FormEvent } from "react";
import { useEffect, useState } from "react";
import { observer } from "mobx-react";
import { Button } from "@makeplane/propel/components/button";
import {
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogHeader,
  DialogHeading,
  DialogMain,
  DialogTitle,
} from "@makeplane/propel/components/dialog";
import { InputField } from "@makeplane/propel/components/input-field";
import { TextAreaField } from "@makeplane/propel/components/text-area-field";
import { EmojiPicker } from "@plane/blocks/emoji-icon-picker";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import type { TWorkItemType, TWorkItemTypePayload } from "@plane/services";
import { workItemTypeErrorMessage } from "@plane/services";
import type { TLogoProps } from "@plane/types";
// local imports
import { workItemTypeStore } from "../store";
import { WorkItemTypeLogo } from "../type-icon";

// The default type's look, for new types: a white icon on a coloured square.
const NEW_TYPE_LOGO: TLogoProps = {
  in_use: "icon",
  icon: { name: "Layers", color: "#ffffff", background_color: "#2563eb" },
};

type Props = {
  workspaceSlug: string;
  projectId: string;
  isOpen: boolean;
  /** The type to edit; none to create one. */
  workItemType?: TWorkItemType;
  onClose: () => void;
};

export const WorkItemTypeFormModal = observer(function WorkItemTypeFormModal(props: Props) {
  const { workspaceSlug, projectId, isOpen, workItemType, onClose } = props;
  const { t } = useTranslation();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [logo, setLogo] = useState<TLogoProps>(NEW_TYPE_LOGO);
  const [isPickerOpen, setIsPickerOpen] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | undefined>();

  useEffect(() => {
    if (!isOpen) return;
    setName(workItemType?.name ?? "");
    setDescription(workItemType?.description ?? "");
    setLogo(workItemType?.logo_props?.in_use ? (workItemType.logo_props as TLogoProps) : NEW_TYPE_LOGO);
    setError(undefined);
  }, [isOpen, workItemType]);

  const isEditing = Boolean(workItemType);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const payload: TWorkItemTypePayload = { name: name.trim(), description, logo_props: logo };
    if (!payload.name) {
      setError(t("work_item_types.create_update.form.name.placeholder"));
      return;
    }
    setIsSubmitting(true);
    try {
      if (workItemType) {
        await workItemTypeStore.update(workspaceSlug, projectId, workItemType.id, payload);
        setToast({
          type: "success",
          title: t("work_item_types.update.toast.success.title"),
          message: t("work_item_types.update.toast.success.message", { name: payload.name }),
        });
      } else {
        await workItemTypeStore.create(workspaceSlug, projectId, payload);
        setToast({
          type: "success",
          title: t("work_item_types.create.toast.success.title"),
          message: t("work_item_types.create.toast.success.message"),
        });
      }
      onClose();
    } catch (failure) {
      setError(
        workItemTypeErrorMessage(failure) ??
          t(
            isEditing
              ? "work_item_types.update.toast.error.message.default"
              : "work_item_types.create.toast.error.message.default"
          )
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <Dialog
      open={isOpen}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DialogContent size="md">
        <form onSubmit={(event) => void handleSubmit(event)} className="flex min-h-0 flex-1 flex-col">
          <DialogMain>
            <DialogHeader>
              <DialogHeading>
                <DialogTitle>
                  {t(isEditing ? "work_item_types.update.title" : "work_item_types.create.title")}
                </DialogTitle>
              </DialogHeading>
            </DialogHeader>
            <DialogBody tabIndex={0}>
              <div className="flex flex-col gap-3">
                <div className="flex w-full items-start gap-2">
                  <EmojiPicker
                    isOpen={isPickerOpen}
                    handleToggle={(open: boolean) => setIsPickerOpen(open)}
                    className="flex shrink-0 items-center justify-center"
                    buttonClassName="flex items-center justify-center rounded-md bg-layer-2 hover:bg-layer-2-hover"
                    label={
                      <span
                        className="grid h-9 w-9 place-items-center rounded-md"
                        aria-label={t("work_item_types.typeb.icon")}
                      >
                        <WorkItemTypeLogo logo={logo} size={22} />
                      </span>
                    }
                    onChange={(value: { type: "emoji" | "icon"; value: unknown }) => {
                      if (value?.type === "emoji") {
                        setLogo({ in_use: "emoji", emoji: { value: value.value as string, url: undefined } });
                      } else if (value?.type === "icon") {
                        const icon = value.value as { name: string; color: string };
                        // A coloured icon goes on the type's square in white, as the default type's does.
                        setLogo({
                          in_use: "icon",
                          icon: { name: icon.name, color: "#ffffff", background_color: icon.color },
                        });
                      }
                      setIsPickerOpen(false);
                    }}
                    defaultIconColor={logo.in_use === "icon" ? logo.icon?.background_color : undefined}
                    defaultOpen={logo.in_use === "emoji" ? "emoji" : "icon"}
                  />
                  <div className="w-full">
                    <InputField
                      id="work-item-type-name"
                      type="text"
                      size="xl"
                      orientation="vertical"
                      value={name}
                      onChange={(event) => {
                        setName(event.target.value);
                        setError(undefined);
                      }}
                      placeholder={t("work_item_types.create_update.form.name.placeholder")}
                      aria-label={t("common.name")}
                      maxLength={255}
                      error={error}
                      required
                      disabled={Boolean(workItemType?.is_epic)}
                    />
                  </div>
                </div>
                <TextAreaField
                  size="xl"
                  autoResize
                  maxRows={6}
                  id="work-item-type-description"
                  placeholder={t("work_item_types.create_update.form.description.placeholder")}
                  aria-label={t("common.description")}
                  value={description}
                  onChange={(event) => setDescription(event.target.value)}
                />
              </div>
            </DialogBody>
          </DialogMain>
          <DialogActions>
            <Button variant="secondary" size="md" stretch="auto" label={t("common.cancel")} onClick={onClose} />
            <Button
              variant="primary"
              size="md"
              stretch="auto"
              type="submit"
              loading={isSubmitting}
              label={
                isSubmitting
                  ? t(isEditing ? "common.updating" : "common.creating")
                  : t(isEditing ? "work_item_types.update.button" : "work_item_types.create.button")
              }
            />
          </DialogActions>
        </form>
      </DialogContent>
    </Dialog>
  );
});
