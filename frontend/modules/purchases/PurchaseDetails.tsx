import { useCallback, useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { ArrowLeftIcon } from "lucide-react"

import { Button } from "@/components/ui/button"

import AddLineDialog from "./AddLineDialog"
import { purchasesApi, purchasesErrorMessage, type Purchase, type PurchaseLine } from "./api"
import EditForm from "./EditForm"
import LinePieces from "./LinePieces"
import LineSummary from "./LineSummary"
import LinkPiecesDialog from "./LinkPiecesDialog"
import { formatDay, formatMoney, fromCents, toCents } from "./money"
import ReceiptSection from "./ReceiptSection"
import RemoveDialog from "./RemoveDialog"
import ReturnDialog from "./ReturnDialog"
import ReturnList from "./ReturnList"
import { errorClass } from "./styles"

type Props = {
  uuid: string
  canRecord: boolean
  shops: string[]
  onBack: () => void
  // After undoing: the articles it had created are still there.
  onUndone: (created: PurchaseLine[]) => void
}

/** One purchase with everything that can be done with it. */
export default function PurchaseDetails({ uuid, canRecord, shops, onBack, onUndone }: Props) {
  const { t, i18n } = useTranslation()
  const [purchase, setPurchase] = useState<Purchase | null>(null)
  const [loadError, setLoadError] = useState<unknown>(null)
  const [editing, setEditing] = useState(false)
  const [adding, setAdding] = useState(false)
  // A line, or the whole purchase.
  const [removing, setRemoving] = useState<PurchaseLine | "all" | null>(null)
  const [returning, setReturning] = useState<PurchaseLine | null>(null)
  const [linking, setLinking] = useState<PurchaseLine | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")

  const load = useCallback(() => purchasesApi.get(uuid).then(setPurchase), [uuid])
  useEffect(() => {
    let active = true
    purchasesApi.get(uuid).then((loaded) => {
      if (active) setPurchase(loaded)
    }).catch((err: unknown) => {
      if (active) setLoadError(err)
    })
    return () => { active = false }
  }, [uuid])

  async function remove(removeStock: boolean, pieces: string[]) {
    if (!purchase || !removing) return
    setBusy(true)
    setError("")
    try {
      if (removing === "all") {
        await purchasesApi.undo(purchase.uuid, removeStock, pieces)
        onUndone(purchase.lines.filter((line) => line.entry_created && line.entry))
        return
      }
      setPurchase(await purchasesApi.removeLine(removing.id, removeStock, pieces))
      setRemoving(null)
    } catch (err) {
      setError(purchasesErrorMessage(err, t, "purchases.errors.undo"))
    }
    setBusy(false)
  }

  const back = <Button type="button" variant="ghost" className="w-fit px-0" onClick={onBack}><ArrowLeftIcon />{t("purchases.backToList")}</Button>
  if (!purchase) {
    return (
      <div className="grid gap-4 text-sm">
        {back}
        {loadError !== null
          ? <p role="alert" className={errorClass}>{purchasesErrorMessage(loadError, t, "purchases.errors.load")}</p>
          : <p className="text-muted-foreground">{t("purchases.loading")}</p>}
      </div>
    )
  }

  const money = (amount: string) => formatMoney(amount, purchase.currency, i18n.language)
  const refunds = purchase.lines.flatMap(({ returns }) => returns).reduce((sum, { refund }) => sum + toCents(refund), 0)
  const facts = [
    [t("purchases.orderNumber"), purchase.order_number],
    [t("purchases.postage"), Number(purchase.postage) > 0 ? money(purchase.postage) : ""],
    [t("purchases.discount"), Number(purchase.discount) > 0 ? `−${money(purchase.discount)}` : ""],
    [t("purchases.note"), purchase.note],
  ].filter(([, value]) => value)
  const unsplit = purchase.total === null && purchase.lines.length > 0 && Number(purchase.postage) + Number(purchase.discount) > 0

  return (
    <div className="grid max-w-3xl gap-6 text-sm">
      {back}
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-xl font-semibold break-words">{purchase.shop}</h2>
          <p className="text-muted-foreground">{purchase.purchased_on ? formatDay(purchase.purchased_on, i18n.language) : t("purchases.noDate")}</p>
        </div>
        {canRecord && !editing && (
          <div className="flex flex-wrap gap-2">
            <Button type="button" variant="outline" onClick={() => setEditing(true)}>{t("purchases.edit")}</Button>
            <Button type="button" variant="destructive" onClick={() => { setError(""); setRemoving("all") }}>{t("purchases.undo")}</Button>
          </div>
        )}
      </header>

      {editing ? (
        <EditForm purchase={purchase} shops={shops} onCancel={() => setEditing(false)} onSaved={(saved) => { setPurchase(saved); setEditing(false) }} />
      ) : (
        <>
          <section className="grid gap-3" aria-labelledby="purchase-lines">
            <h3 id="purchase-lines" className="text-base font-semibold">{t("purchases.articles")}</h3>
            {purchase.lines.length === 0 ? <p className="text-muted-foreground">{t("purchases.noLines")}</p> : (
              <ul className="divide-y rounded-xl border bg-card">
                {purchase.lines.map((line) => (
                  <li key={line.id} className="flex flex-wrap items-start justify-between gap-2 p-3">
                    <LineSummary line={line} purchase={purchase} />
                    {canRecord && (
                      <div className="flex flex-wrap gap-1">
                        {line.entry && line.pieces.length < line.quantity && (
                          <Button type="button" variant="ghost" aria-label={t("purchases.pieces.ofArticle", { name: line.entry_name })} onClick={() => setLinking(line)}>{t("purchases.pieces.title")}</Button>
                        )}
                        {line.left > 0 && <Button type="button" variant="ghost" aria-label={t("purchases.returns.addName", { name: line.entry_name })} onClick={() => setReturning(line)}>{t("purchases.returns.add")}</Button>}
                        <Button type="button" variant="ghost" aria-label={t("purchases.line.removeName", { name: line.entry_name })} onClick={() => { setError(""); setRemoving(line) }}>{t("purchases.line.remove")}</Button>
                      </div>
                    )}
                    <LinePieces line={line} canRecord={canRecord} onChanged={setPurchase} />
                    <ReturnList line={line} currency={purchase.currency} canRecord={canRecord} onChanged={setPurchase} />
                  </li>
                ))}
              </ul>
            )}
            {unsplit && <p className="text-muted-foreground">{t("purchases.unsplit")}</p>}
            {canRecord && <Button type="button" variant="outline" className="justify-self-start" onClick={() => setAdding(true)}>{t("purchases.line.add")}</Button>}
          </section>
          {facts.length > 0 && <dl className="grid gap-2">
            {facts.map(([label, value]) => (
              <div key={label} className="grid gap-x-4 sm:grid-cols-[10rem_1fr]">
                <dt className="text-muted-foreground">{label}</dt>
                <dd className="min-w-0 break-words whitespace-pre-wrap">{value}</dd>
              </div>
            ))}
          </dl>}
          <div className="grid gap-1">
            <p className="text-base font-semibold">{purchase.total === null ? t("purchases.totalUnknown") : t("purchases.total", { total: money(purchase.total) })}</p>
            {refunds > 0 && <p>{t("purchases.returns.refunded", { refund: money(fromCents(refunds)) })}</p>}
          </div>
        </>
      )}
      <ReceiptSection purchase={purchase} canRecord={canRecord} onChanged={load} />

      {adding && <AddLineDialog purchase={purchase} onClose={() => setAdding(false)} onAdded={(changed) => { setPurchase(changed); setAdding(false) }} />}
      {linking?.entry && (
        <LinkPiecesDialog line={{ ...linking, entry: linking.entry }} onClose={() => setLinking(null)} onLinked={(changed) => { setPurchase(changed); setLinking(null) }} />
      )}
      {returning && (
        <ReturnDialog line={returning} purchase={purchase} onClose={() => setReturning(null)} onReturned={(changed) => { setPurchase(changed); setReturning(null) }} />
      )}
      {removing && (
        <RemoveDialog
          title={removing === "all" ? t("purchases.remove.title") : t("purchases.remove.lineTitle", { name: removing.entry_name })}
          description={t(removing === "all" ? "purchases.remove.description" : "purchases.remove.lineDescription")}
          confirm={t(removing === "all" ? "purchases.undo" : "purchases.line.remove")}
          lines={removing === "all" ? purchase.lines : [removing]} piecesInStock={purchase.pieces_in_stock ?? {}}
          busy={busy} error={error} onConfirm={(removeStock, pieces) => void remove(removeStock, pieces)} onClose={() => setRemoving(null)}
        />
      )}
    </div>
  )
}
