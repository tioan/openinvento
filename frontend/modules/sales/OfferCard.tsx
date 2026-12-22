import { useEffect, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Switch } from "@/components/ui/switch"
import { Textarea } from "@/components/ui/textarea"
import type { SlotProps } from "@/slots/slot-manager"
import { announceArticleQuantity } from "@/utils/article-quantity"

import { salesApi, salesErrorMessage, unheldPieces, type EntrySales, type Hold, type StockMode } from "./api"
import CurrencySelect from "./CurrencySelect"
import HoldDialog from "./HoldDialog"
import HoldList from "./HoldList"
import { paidLabel, priceLabel } from "./prices"
import SellDialog from "./SellDialog"
import { selectClass } from "./styles"

type PriceKind = "price" | "offer" | "free"
type Draft = { kind: PriceKind; price: string; negotiable: boolean; note: string; stockMode: StockMode; stockNumber: string; currency: string }

function toDraft({ offer, currency }: EntrySales): Draft {
  const price = offer?.price ?? null
  return {
    kind: offer && price === null ? "offer" : offer && Number(price) === 0 ? "free" : "price",
    price: price !== null && Number(price) > 0 ? price : "",
    negotiable: offer?.negotiable ?? false,
    note: offer?.note ?? "",
    stockMode: offer?.stock_mode ?? "keep",
    stockNumber: String(offer?.stock_number ?? 0),
    currency,
  }
}

/** What the server calculates too, for a draft that isn't saved yet. */
function piecesForSale(draft: Draft, quantity: number) {
  const number = Number(draft.stockNumber) || 0
  return Math.max(draft.stockMode === "fixed" ? Math.min(number, quantity) : quantity - number, 0)
}

/** Offers an article for sale and records what was sold, shown in the entry-details slot. */
export default function OfferCard({ entryUuid, entryType }: SlotProps["entry-details"]) {
  if (entryType !== "article") return null
  // Entry pages stay mounted when navigating to another entry; a new card keeps one entry's state off the next.
  return <ArticleOfferCard key={entryUuid} entryUuid={entryUuid} />
}

function ArticleOfferCard({ entryUuid }: { entryUuid: string }) {
  const { t, i18n } = useTranslation()
  const [current, setCurrent] = useState<EntrySales | null>(null)
  // The form; null while the article isn't for sale.
  const [draft, setDraft] = useState<Draft | null>(null)
  const [busy, setBusy] = useState(false)
  // The held pieces to sell, or true for others.
  const [selling, setSelling] = useState<Hold | boolean>(false)
  const [holding, setHolding] = useState(false)
  const [error, setError] = useState("")
  // Translated when shown, so a language change doesn't load the card again.
  const [loadError, setLoadError] = useState<unknown>(null)

  function show(loaded: EntrySales) {
    setCurrent(loaded)
    setDraft(loaded.offer && !loaded.offer.ended_at ? toDraft(loaded) : null)
  }

  useEffect(() => {
    let active = true
    salesApi.entry(entryUuid).then((loaded) => {
      if (active) show(loaded)
    }).catch((err: unknown) => {
      if (active) setLoadError(err)
    })
    return () => { active = false }
  }, [entryUuid])

  async function run(action: () => Promise<void>, fallbackKey: string) {
    setBusy(true)
    setError("")
    try {
      await action()
    } catch (err) {
      setError(salesErrorMessage(err, t, fallbackKey))
    } finally {
      setBusy(false)
    }
  }

  function toggle(checked: boolean) {
    if (!current) return
    setError("")
    if (checked) {
      const next = toDraft(current)
      // A fixed number that is sold out starts with everything there is.
      setDraft(next.stockMode === "fixed" && next.stockNumber === "0" ? { ...next, stockNumber: String(Math.max(current.quantity, 1)) } : next)
    } else if (!current.offer || current.offer.ended_at) {
      setDraft(null)
    } else {
      void run(async () => {
        await salesApi.withdraw(entryUuid)
        show({ ...current, offer: null })
      }, "sales.errors.save")
    }
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!current || !draft) return
    void run(async () => {
      if (draft.kind === "price" && draft.currency !== current.currency) await salesApi.setCurrency(current.inventory, draft.currency)
      show(await salesApi.offer(entryUuid, {
        price: draft.kind === "offer" ? null : draft.kind === "free" ? "0" : draft.price,
        negotiable: draft.kind === "price" && draft.negotiable,
        note: draft.note.trim(),
        stock_mode: draft.stockMode,
        stock_number: Number(draft.stockNumber),
      }))
    }, "sales.errors.save")
  }

  function release(hold: Hold) {
    if (!window.confirm(t("sales.releaseConfirm"))) return
    void run(async () => {
      await salesApi.release(hold.id)
      show(await salesApi.entry(entryUuid))
    }, "sales.errors.save")
  }

  function handleChanged() {
    setSelling(false)
    setHolding(false)
    void run(async () => {
      const loaded = await salesApi.entry(entryUuid)
      show(loaded)
      announceArticleQuantity({ article: entryUuid, quantity: loaded.quantity })
    }, "sales.errors.load")
  }

  if (!current) {
    return loadError !== null
      ? <p role="alert" className="text-sm text-destructive">{salesErrorMessage(loadError, t, "sales.errors.load")}</p>
      : null
  }

  const offer = current.offer && !current.offer.ended_at ? current.offer : null
  const unsaved = draft !== null && (!offer || JSON.stringify(draft) !== JSON.stringify(toDraft(current)))
  const change = (changes: Partial<Draft>) => setDraft((previous) => previous && { ...previous, ...changes })
  const forSale = draft ? piecesForSale(draft, current.quantity) : 0
  // With a single piece there is nothing to divide.
  const showStock = draft !== null && (current.quantity > 1 || draft.stockMode === "fixed" || draft.stockNumber !== "0")
  const sale = current.last_sale

  return (
    <section className="grid gap-4 rounded-xl border bg-muted/15 p-4 text-sm sm:p-5" aria-labelledby={`sales-${entryUuid}`}>
      <h2 id={`sales-${entryUuid}`} className="font-semibold">{t("modules.sales.name")}</h2>
      <div className="flex items-start justify-between gap-4">
        <label htmlFor={`sales-enable-${entryUuid}`}>
          <span className="block font-medium">{t("sales.forSale")}</span>
          <span className="block text-muted-foreground">{t("sales.forSaleHint")}</span>
        </label>
        <Switch id={`sales-enable-${entryUuid}`} checked={draft !== null} disabled={busy} onCheckedChange={toggle} />
      </div>

      {draft && (
        <form className="grid gap-4" onSubmit={save}>
          <div className="grid items-start gap-4 sm:grid-cols-2">
            <label className="grid gap-1.5 font-medium">
              {t("sales.price")}
              <select className={selectClass} value={draft.kind} disabled={busy} onChange={(event) => change({ kind: event.target.value as PriceKind })}>
                <option value="price">{t("sales.kindPrice")}</option>
                <option value="offer">{t("sales.makeOffer")}</option>
                <option value="free">{t("sales.giveAway")}</option>
              </select>
            </label>
            {draft.kind === "price" && (
              <label className="grid gap-1.5 font-medium">
                {current.currency ? t("sales.pricePerPieceIn", { currency: current.currency }) : t("sales.pricePerPiece")}
                <Input type="number" min={0.01} max={99999999.99} step="0.01" required value={draft.price} disabled={busy} onChange={(event) => change({ price: event.target.value })} />
              </label>
            )}
            {draft.kind === "price" && !current.currency && (
              <label className="grid gap-1.5 font-medium">
                {t("sales.currency")}
                <CurrencySelect value={draft.currency} disabled={busy} required onChange={(currency) => change({ currency })} />
                <span className="font-normal text-muted-foreground">{t("sales.currencyHint")}</span>
              </label>
            )}
          </div>
          {draft.kind === "price" && (
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={draft.negotiable} disabled={busy} onChange={(event) => change({ negotiable: event.target.checked })} />
              {t("sales.negotiable")}
            </label>
          )}
          {showStock && (
            <div className="grid gap-1.5">
              <div className="grid gap-4 sm:grid-cols-2">
                <label className="grid gap-1.5 font-medium">
                  {t("sales.stock")}
                  <select className={selectClass} value={draft.stockMode} disabled={busy} onChange={(event) => change({ stockMode: event.target.value as StockMode, stockNumber: event.target.value === "fixed" ? String(Math.max(forSale, 1)) : String(Math.max(current.quantity - forSale, 0)) })}>
                    <option value="keep">{t("sales.modeKeep")}</option>
                    <option value="fixed">{t("sales.modeFixed")}</option>
                  </select>
                </label>
                <label className="grid gap-1.5 font-medium">
                  {t(draft.stockMode === "keep" ? "sales.piecesToKeep" : "sales.piecesForSale")}
                  <Input type="number" min={draft.stockMode === "fixed" ? 1 : 0} max={2147483647} step={1} required value={draft.stockNumber} disabled={busy} onChange={(event) => change({ stockNumber: event.target.value })} />
                </label>
              </div>
              <p className="text-muted-foreground">{t(draft.stockMode === "keep" ? "sales.modeKeepHint" : "sales.modeFixedHint")}</p>
            </div>
          )}
          <label className="grid gap-1.5 font-medium">
            {t("sales.note")}
            <Textarea maxLength={1000} value={draft.note} disabled={busy} placeholder={t("sales.notePlaceholder")} onChange={(event) => change({ note: event.target.value })} />
          </label>
          <p>
            {t("sales.summary", { forSale, quantity: current.quantity, rest: Math.max(current.quantity - forSale, 0) })}
            {forSale === 0 && <span className="block text-muted-foreground">{t("sales.paused")}</span>}
          </p>
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={busy || !unsaved}>{busy ? t("sales.saving") : t("sales.save")}</Button>
            {offer && <Button type="button" variant="outline" disabled={busy || unsaved || offer.sellable_pieces === 0} onClick={() => setSelling(true)}>{t("sales.sell")}</Button>}
            {offer && <Button type="button" variant="outline" disabled={busy || unsaved || unheldPieces(offer) === 0} onClick={() => setHolding(true)}>{t("sales.hold")}</Button>}
          </div>
          {offer && !unsaved && offer.sellable_pieces < unheldPieces(offer) && <p>{t("sales.lentOut", { count: offer.sellable_pieces })}</p>}
          {!offer && <p className="text-muted-foreground">{t("sales.notSavedYet")}</p>}
          {offer && !unsaved && <p className="text-muted-foreground">{t("sales.offeredFor", { price: priceLabel(offer, current.currency, t, i18n.language) })}</p>}
        </form>
      )}
      {offer && <HoldList offer={offer} busy={busy || unsaved} onSell={setSelling} onRelease={release} />}

      {sale && (
        <p className="border-t pt-3 text-muted-foreground">
          {t(current.offer?.ended_at ? "sales.soldOut" : "sales.lastSale", {
            count: sale.quantity,
            date: new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium" }).format(new Date(sale.sold_at)),
            price: paidLabel(sale.price, sale.currency, t, i18n.language),
          })}
        </p>
      )}
      {error && <p role="alert" className="text-destructive">{error}</p>}
      {selling && offer && <SellDialog entryUuid={entryUuid} offer={offer} hold={selling === true ? undefined : selling} currency={current.currency} onSold={handleChanged} onClose={() => setSelling(false)} />}
      {holding && offer && <HoldDialog entryUuid={entryUuid} offer={offer} onHeld={handleChanged} onClose={() => setHolding(false)} />}
    </section>
  )
}
