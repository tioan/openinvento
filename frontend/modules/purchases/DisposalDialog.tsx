import { useEffect, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { MarkdownEditor } from "@/components/ui/markdown-editor"

import { purchasesApi, purchasesErrorMessage, type Disposal, type DisposalFields, type DisposalReason } from "./api"
import CurrencySelect from "./CurrencySelect"
import { disposalReasons } from "./disposals"
import EntryPicker, { type Option } from "./EntryPicker"
import GoingPieces from "./GoingPieces"
import { today } from "./money"
import { dialogClass, errorClass, selectClass } from "./styles"
import { useArticleDetails } from "./useArticleDetails"

type Props = {
  inventory: string
  currency: string
  /** The article the pieces are from. Without one, the member chooses it. */
  article?: string
  /** Change what was entered about this one instead of recording a new one. */
  disposal?: Disposal
  onSaved: (disposal: Disposal) => void
  onClose: () => void
}

const nobody = new Set<string>()

/** Pieces were given away, broke, got lost or were stolen: how many, when, and what came back for them. */
export default function DisposalDialog({ inventory, currency, article, disposal, onSaved, onClose }: Props) {
  const { t } = useTranslation()
  const [fields, setFields] = useState<Omit<DisposalFields, "reason"> & { reason: DisposalReason | "" }>(() => disposal ? {
    reason: disposal.reason, disposed_on: disposal.disposed_on, recipient: disposal.recipient, note: disposal.note,
    received: Number(disposal.received) > 0 ? disposal.received : "", received_currency: disposal.received_currency,
  } : { reason: "", disposed_on: today(inventory), recipient: "", received: "", received_currency: currency, note: "" })
  const [entry, setEntry] = useState(article ?? "")
  const [quantity, setQuantity] = useState("1")
  const [removeStock, setRemoveStock] = useState(true)
  // Null until the member changes what is suggested.
  const [chosen, setChosen] = useState<string[] | null>(null)
  const [articles, setArticles] = useState<Option[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const { details, failed } = useArticleDetails(disposal ? "" : entry)
  const change = (changes: Partial<typeof fields>) => setFields((current) => ({ ...current, ...changes }))
  const choosesArticle = !disposal && !article

  useEffect(() => {
    if (!choosesArticle) return
    let active = true
    purchasesApi.entries(inventory).then((entries) => {
      if (active) setArticles(entries.filter(({ type }) => type === "article").map(({ uuid, name }) => ({ uuid, label: name })))
    }).catch((err: unknown) => {
      if (active) setError(purchasesErrorMessage(err, t, "purchases.disposals.articlesError"))
    })
    return () => { active = false }
  }, [choosesArticle, inventory, t])

  const count = Number(quantity) || 0
  const stock = details?.quantity ?? 0
  // Those that are gone already may be what this is about, unless it is known why.
  const pieces = (details?.pieces ?? []).filter((piece) => !piece.disposed && !piece.returned && !piece.sold).sort((a, b) => Number(a.gone) - Number(b.gone))
  const inStock = pieces.filter((piece) => !piece.gone).map(({ uuid }) => uuid)
  // If everything goes, all recorded pieces go. Otherwise only the member knows which ones.
  const selected = chosen ?? (count >= stock && inStock.length <= count ? inStock : [])

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!disposal && !entry) {
      setError(t("purchases.disposals.chooseArticle"))
      return
    }
    const cleaned: DisposalFields = {
      ...fields, reason: fields.reason as DisposalReason, received: fields.received || "0", recipient: fields.recipient.trim(), note: fields.note.trim(),
    }
    setBusy(true)
    setError("")
    try {
      onSaved(disposal
        ? await purchasesApi.changeDisposal(disposal.id, cleaned)
        : await purchasesApi.dispose(inventory, { ...cleaned, entry, quantity: count, remove_stock: removeStock, pieces: selected }))
    } catch (err) {
      setError(purchasesErrorMessage(err, t, "purchases.errors.save"))
      setBusy(false)
    }
  }

  const name = disposal?.entry_name ?? (article ? details?.name : undefined)
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose() }} disablePointerDismissal>
      <DialogContent className={`${dialogClass} sm:max-w-md`}>
        <form className="grid min-w-0 gap-4" onSubmit={handleSubmit} onChange={() => setError("")}>
          <DialogHeader>
            <DialogTitle className="break-words">{name ? t("purchases.disposals.titleOf", { name }) : t("purchases.disposals.add")}</DialogTitle>
            <DialogDescription>{t(disposal ? "purchases.disposals.changeHint" : "purchases.disposals.hint")}</DialogDescription>
          </DialogHeader>
          {choosesArticle && (
            <EntryPicker
              label={t("purchases.line.article")} options={articles} value={entry} disabled={busy}
              placeholder={t("purchases.line.chooseArticle")} empty={t("purchases.line.nothingFound")} onChange={(uuid) => { setEntry(uuid); setChosen(null); setError("") }}
            />
          )}
          <div className="grid grid-cols-2 gap-3">
            <label className="grid content-start gap-1.5 font-medium">
              {t("purchases.disposals.reason")}
              <select className={selectClass} required value={fields.reason} disabled={busy} onChange={(event) => change({ reason: event.target.value as DisposalReason })}>
                <option value="" disabled>{t("purchases.disposals.chooseReason")}</option>
                {disposalReasons.map((reason) => <option key={reason} value={reason}>{t(`purchases.disposals.reasons.${reason}`)}</option>)}
              </select>
            </label>
            <label className="grid content-start gap-1.5 font-medium">
              {t("purchases.disposals.date")}
              <Input type="date" required value={fields.disposed_on} disabled={busy} onChange={(event) => change({ disposed_on: event.target.value })} />
            </label>
          </div>
          {!disposal && (
            <label className="grid gap-1.5 font-medium">
              {t("purchases.line.quantity")}
              <Input type="number" min={1} max={1000000} step={1} required value={quantity} disabled={busy} onChange={(event) => { setQuantity(event.target.value); setChosen(null) }} />
            </label>
          )}
          {failed && <p role="alert" className={errorClass}>{t("purchases.pieces.loadError")}</p>}
          {pieces.length > 0 && count > 0 && (
            <GoingPieces title={t("purchases.disposals.which")} pieces={pieces} bought={nobody} count={count} selected={selected} onChange={setChosen} />
          )}
          {details && (
            <label className="flex items-start gap-2">
              <input type="checkbox" className="mt-1" checked={removeStock} disabled={busy} onChange={(event) => setRemoveStock(event.target.checked)} />
              <span>
                {t("purchases.returns.removeStock")}
                <span className="block text-muted-foreground">{t("purchases.disposals.removeStockHint", { stock })}</span>
              </span>
            </label>
          )}
          <label className="grid gap-1.5 font-medium">
            {t("purchases.disposals.recipient")}
            <Input maxLength={200} value={fields.recipient} disabled={busy} onChange={(event) => change({ recipient: event.target.value })} />
          </label>
          <div className="grid gap-1.5">
            <div className="grid grid-cols-2 gap-3">
              <label className="grid content-start gap-1.5 font-medium">
                {t("purchases.disposals.received")}
                <Input type="number" min={0} max={99999999.99} step="0.01" value={fields.received} disabled={busy} onChange={(event) => change({ received: event.target.value })} />
              </label>
              <label className="grid min-w-0 content-start gap-1.5 font-medium">
                {t("purchases.fields.currency")}
                <CurrencySelect value={fields.received_currency} disabled={busy} onChange={(received_currency) => change({ received_currency })} />
              </label>
            </div>
            <p className="text-muted-foreground">{t("purchases.disposals.receivedHint")}</p>
          </div>
          <div className="grid gap-1.5 font-medium">
            <p>{t("purchases.fields.note")}</p>
            <fieldset disabled={busy} className="min-w-0 font-normal">
              <MarkdownEditor label={t("purchases.fields.note")} rows={3} maxLength={2000} value={fields.note} onChange={(note) => change({ note })} initiallyEditing showApplyButton={false} />
            </fieldset>
          </div>
          {error && <p role="alert" className={errorClass}>{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={busy} onClick={onClose}>{t("purchases.cancel")}</Button>
            <Button type="submit" disabled={busy || (!disposal && entry !== "" && !details)}>{busy ? t("purchases.saving") : t("purchases.save")}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
