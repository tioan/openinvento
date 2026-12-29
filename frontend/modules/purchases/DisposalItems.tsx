import { useState } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import { Button } from "@/components/ui/button"
import { MarkdownContent } from "@/components/ui/markdown-content"
import { pieceName } from "@/utils/pieces"

import { purchasesApi, purchasesErrorMessage, type Disposal } from "./api"
import DisposalDialog from "./DisposalDialog"
import { disposalValue } from "./disposals"
import { formatDay, formatMoney } from "./money"
import { errorClass } from "./styles"

type Props = {
  inventory: string
  disposals: Disposal[]
  canRecord: boolean
  /** On the page of an article, its name and place are known. */
  withArticle?: boolean
  onChanged: (disposal: Disposal) => void
  onUndone: (disposal: Disposal) => void
}

/** Disposals with everything that can be done with them. */
export default function DisposalItems({ inventory, disposals, canRecord, withArticle = false, onChanged, onUndone }: Props) {
  const { t, i18n } = useTranslation()
  const [editing, setEditing] = useState<Disposal | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")

  async function run(action: () => Promise<void>, fallback: string) {
    setBusy(true)
    setError("")
    try {
      await action()
    } catch (err) {
      setError(purchasesErrorMessage(err, t, fallback))
    }
    setBusy(false)
  }

  function undo(disposal: Disposal) {
    const back = disposal.entry && disposal.stock_removed > 0
      ? t("purchases.disposals.undoConfirmStock", { count: disposal.stock_removed })
      : t("purchases.disposals.undoConfirm")
    if (!window.confirm(back)) return
    void run(async () => { await purchasesApi.undoDisposal(disposal.id); onUndone(disposal) }, "purchases.errors.undo")
  }

  return (
    <div className="grid gap-2">
      <ul className="divide-y rounded-lg border bg-card">
        {disposals.map((disposal) => (
          <li key={disposal.id} className="grid gap-1 p-3">
            <div className="flex flex-wrap items-baseline justify-between gap-x-4">
              <p className="min-w-0 font-medium wrap-anywhere">
                {withArticle && <>{disposal.quantity > 1 && `${disposal.quantity} × `}{disposal.entry ? <Link to={`/app/articles/${disposal.entry}`} className="hover:text-primary">{disposal.entry_name}</Link> : disposal.entry_name}: </>}
                {t(`purchases.disposals.reasons.${disposal.reason}`)}
                {!withArticle && <> ({t("purchases.disposals.pieces", { count: disposal.quantity })})</>}
              </p>
              <p className="text-muted-foreground">{formatDay(disposal.disposed_on, i18n.language)}</p>
            </div>
            {withArticle && disposal.place.length > 0 && <p className="wrap-anywhere text-muted-foreground">{disposal.place.join(" › ")}</p>}
            {disposal.pieces.length > 0 && <p className="wrap-anywhere">{disposal.pieces.map(pieceName).join(", ")}</p>}
            {disposalValue(disposal, t, i18n.language).map((text) => <p key={text}>{text}</p>)}
            {Number(disposal.received) > 0 && <p>{t("purchases.disposals.receivedAmount", { amount: formatMoney(disposal.received, disposal.received_currency, i18n.language) })}</p>}
            {disposal.recipient && <p className="wrap-anywhere">{t("purchases.disposals.to", { name: disposal.recipient })}</p>}
            {disposal.note && <div className="wrap-anywhere text-muted-foreground"><MarkdownContent source={disposal.note} /></div>}
            {canRecord && (
              <div className="mt-1 flex flex-wrap gap-2">
                <Button type="button" variant="outline" size="sm" disabled={busy} aria-label={t("purchases.disposals.changeName", { name: disposal.entry_name })} onClick={() => setEditing(disposal)}>{t("purchases.disposals.change")}</Button>
                {disposal.entry && (
                  <Button type="button" variant="outline" size="sm" disabled={busy} aria-label={t("purchases.disposals.valueAgainName", { name: disposal.entry_name })} onClick={() => void run(async () => onChanged(await purchasesApi.valueDisposal(disposal.id)), "purchases.errors.save")}>{t("purchases.disposals.valueAgain")}</Button>
                )}
                <Button type="button" variant="outline" size="sm" disabled={busy} aria-label={t("purchases.disposals.undoName", { name: disposal.entry_name })} onClick={() => undo(disposal)}>{t("purchases.disposals.undo")}</Button>
              </div>
            )}
          </li>
        ))}
      </ul>
      {error && <p role="alert" className={errorClass}>{error}</p>}
      {editing && (
        <DisposalDialog
          inventory={inventory} currency={editing.received_currency} disposal={editing}
          onSaved={(saved) => { onChanged(saved); setEditing(null) }} onClose={() => setEditing(null)}
        />
      )}
    </div>
  )
}
