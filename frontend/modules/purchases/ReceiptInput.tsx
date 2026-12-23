import { useTranslation } from "react-i18next"

import { Input } from "@/components/ui/input"

import type { ReceiptDraft } from "./receipts"

type Props = { value: ReceiptDraft; disabled: boolean; onChange: (receipt: ReceiptDraft) => void }

/** Files, a link, or both. */
export default function ReceiptInput({ value, disabled, onChange }: Props) {
  const { t } = useTranslation()
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <label className="grid min-w-0 content-start gap-1.5 font-medium">
        {t("purchases.receipts.file")}
        <Input
          // A file input can't be set, so an emptied draft gets a new one.
          key={value.files.length === 0 ? "empty" : "chosen"}
          type="file" multiple accept=".pdf,.jpg,.jpeg,.png" disabled={disabled}
          onChange={(event) => {
            const files = Array.from(event.target.files ?? [])
            // Closing the file dialog without a choice keeps the earlier one.
            if (files.length > 0) onChange({ ...value, files })
          }}
        />
        <span className="font-normal break-words text-muted-foreground">
          {value.files.length > 0 ? value.files.map(({ name }) => name).join(", ") : t("purchases.receipts.fileHint")}
        </span>
      </label>
      <label className="grid min-w-0 content-start gap-1.5 font-medium">
        {t("purchases.receipts.link")}
        <Input type="url" maxLength={2000} pattern="[Hh][Tt][Tt][Pp][Ss]?://.+" title={t("purchases.receipts.linkHint")} placeholder="https://" value={value.link} disabled={disabled} onChange={(event) => onChange({ ...value, link: event.target.value })} />
      </label>
    </div>
  )
}
