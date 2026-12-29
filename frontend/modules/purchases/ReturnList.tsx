import { useState } from "react"
import { useTranslation } from "react-i18next"
import { Trash2Icon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { pieceName } from "@/utils/pieces"

import { purchasesApi, purchasesErrorMessage, type Purchase, type PurchaseLine, type PurchaseReturn } from "./api"
import { formatDay, formatMoney } from "./money"
import { errorClass } from "./styles"

type Props = { line: PurchaseLine; currency: string; canRecord: boolean; onChanged: (purchase: Purchase) => void }

/** What went back to the shop from one line. */
export default function ReturnList({ line, currency, canRecord, onChanged }: Props) {
  const { t, i18n } = useTranslation()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  if (line.returns.length === 0) return null

  async function remove(returned: PurchaseReturn) {
    const back = line.stock !== null && returned.stock_removed > 0
      ? t("purchases.returns.deleteConfirmStock", { count: returned.stock_removed })
      : t("purchases.returns.deleteConfirm")
    if (!window.confirm(back)) return
    setBusy(true)
    setError("")
    try {
      onChanged(await purchasesApi.deleteReturn(returned.id))
    } catch (err) {
      setError(purchasesErrorMessage(err, t, "purchases.errors.undo"))
    }
    setBusy(false)
  }

  return (
    <div className="grid basis-full gap-2">
      <ul className="grid gap-1 border-l-2 pl-3" aria-label={t("purchases.returns.of", { name: line.entry_name })}>
        {line.returns.map((returned) => (
          <li key={returned.id} className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <p>
                {t("purchases.returns.some", { count: returned.quantity })}
                {Number(returned.refund) > 0 && <>, {t("purchases.returns.withRefund", { refund: formatMoney(returned.refund, currency, i18n.language) })}</>}
              </p>
              {line.pieces.some((piece) => piece.returned === returned.id) && (
                <p className="wrap-anywhere">{line.pieces.filter((piece) => piece.returned === returned.id).map(pieceName).join(", ")}</p>
              )}
              {(returned.returned_on || returned.note) && (
                <p className="break-words text-muted-foreground">
                  {[returned.returned_on && formatDay(returned.returned_on, i18n.language), returned.note].filter(Boolean).join(" · ")}
                </p>
              )}
            </div>
            {canRecord && (
              <Button type="button" variant="ghost" size="icon-sm" disabled={busy} aria-label={t("purchases.returns.deleteName", { name: line.entry_name })} onClick={() => void remove(returned)}><Trash2Icon /></Button>
            )}
          </li>
        ))}
      </ul>
      {error && <p role="alert" className={errorClass}>{error}</p>}
    </div>
  )
}
