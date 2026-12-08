/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { ConfirmDialog } from "@plane/blocks/dialog";
import { useTranslation } from "@plane/i18n";

type Props = {
  isOpen: boolean;
  count: number;
  onClose: () => void;
  onConfirm: () => Promise<void>;
};

/** Asks before deleting the selected work items: deleting can't be undone. */
export function BulkDeleteModal(props: Props) {
  const { isOpen, count, onClose, onConfirm } = props;
  const { t } = useTranslation();
  const [isDeleting, setIsDeleting] = useState(false);

  const handleSubmit = async () => {
    setIsDeleting(true);
    try {
      await onConfirm();
    } finally {
      setIsDeleting(false);
      onClose();
    }
  };

  return (
    <ConfirmDialog
      isOpen={isOpen}
      handleClose={onClose}
      handleSubmit={handleSubmit}
      isSubmitting={isDeleting}
      title={t("bulk_operations.delete_modal.title", { count })}
      content={t("bulk_operations.delete_modal.content", { count })}
    />
  );
}
