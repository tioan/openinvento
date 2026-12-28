import { useTranslation } from "react-i18next"

import { BulkDialog } from "@/components/bulk/BulkDialog"
import type { ListActionProps } from "@/slots/slot-manager"

import { loansApi } from "./api"

/** Switches lending of the selected articles and boxes off or on. For a single one, see LendableCard. */
function LendableDialog({ lendable, entries, onClose, onDeselect }: ListActionProps & { lendable: boolean }) {
  const { t } = useTranslation()
  const action = lendable ? "turnOn" : "turnOff"
  return (
    <BulkDialog
      title={t(`loans.lendable.${action}.action`)}
      description={t(`loans.lendable.${action}.description`, { count: entries.length })}
      submitLabel={t(`loans.lendable.${action}.submit`)}
      disabled={false}
      submit={() => loansApi.setLendableMany(entries.map(({ uuid }) => uuid), lendable)}
      onClose={onClose}
      onDeselect={onDeselect}
    >
      {null}
    </BulkDialog>
  )
}

export const LendingOffDialog = (props: ListActionProps) => <LendableDialog {...props} lendable={false} />

export const LendingOnDialog = (props: ListActionProps) => <LendableDialog {...props} lendable />
