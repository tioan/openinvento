import { useEffect, useEffectEvent, useRef, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import { askConfirm } from "@/components/confirm/confirm"
import { NoteField, NoteText } from "@/components/notes"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Switch } from "@/components/ui/switch"
import { useCan } from "@/hooks/use-can"
import type { SlotProps } from "@/slots/slot-manager"
import { announceArticleQuantity, subscribeToArticleQuantity } from "@/utils/article-quantity"

import { salesApi, salesErrorMessage, type EntrySales, type Hold, type StockMode } from "./api"
import HoldDialog from "./HoldDialog"
import HoldList from "./HoldList"
import OfferPhotos from "./OfferPhotos"
import PriceFields from "./PriceFields"
import { paidLabel, priceLabel, toPriceDraft, toPriceInput, type PriceDraft } from "./prices"
import SellDialog from "./SellDialog"
import { selectClass } from "./styles"

type Draft = PriceDraft & { note: string; internalNote: string; stockMode: StockMode; stockNumber: string; onlyInKits: boolean }

function toDraft({ offer, currency }: EntrySales): Draft {
  return {
    ...toPriceDraft(offer, currency),
    note: offer?.note ?? "",
    internalNote: offer?.internal_note ?? "",
    stockMode: offer?.stock_mode ?? "keep",
    stockNumber: String(offer?.stock_number ?? 0),
    onlyInKits: offer?.only_in_kits ?? false,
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
  const canEdit = useCan("edit")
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

  // Counts what is shown or being loaded, so a late answer doesn't replace something newer.
  const latest = useRef(0)

  function show(loaded: EntrySales) {
    latest.current += 1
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

  // Another module, such as the purchases, can change the quantity while the card is open. What is typed stays.
  const reloadStock = useEffectEvent(async (changed: string) => {
    if (changed !== entryUuid) return
    const reload = ++latest.current
    try {
      const loaded = await salesApi.entry(entryUuid)
      if (reload === latest.current) setCurrent(loaded)
    } catch {
      // The card keeps the old quantity until the page is loaded again.
    }
  })
  useEffect(() => subscribeToArticleQuantity(({ article }) => void reloadStock(article)), [])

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
      void withdraw(current)
    }
  }

  /** Takes the article off sale, which deletes its offer. */
  async function withdraw(shown: EntrySales) {
    // With held pieces the server refuses, and says so.
    if (!shown.offer?.holds.length && !await askConfirm({
      title: t("sales.withdrawQuestion.title"),
      text: t("sales.withdrawQuestion.text"),
      action: t("sales.kits.withdraw"),
      destructive: true,
    })) return
    void run(async () => {
      await salesApi.withdraw(entryUuid)
      show({ ...shown, offer: null })
    }, "sales.errors.save")
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!current || !draft) return
    void run(async () => {
      if (draft.kind === "price" && draft.currency !== current.currency) await salesApi.changeSettings(current.inventory, { currency: draft.currency })
      show(await salesApi.offer(entryUuid, {
        ...toPriceInput(draft),
        note: draft.note.trim(),
        internal_note: draft.internalNote.trim(),
        stock_mode: draft.stockMode,
        stock_number: Number(draft.stockNumber),
        only_in_kits: draft.onlyInKits,
      }))
    }, "sales.errors.save")
  }

  async function release(hold: Hold) {
    if (!await askConfirm({
      title: t("sales.releaseQuestion.title"),
      text: t("sales.releaseQuestion.text"),
      action: t("sales.release"),
    })) return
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
  const { kits } = current
  if (!canEdit && !offer && !sale && kits.length === 0) return null

  return (
    <section className="grid gap-4 rounded-xl border bg-muted/15 p-4 text-sm sm:p-5" aria-labelledby={`sales-${entryUuid}`}>
      <h2 id={`sales-${entryUuid}`} className="font-semibold">{t("modules.sales.name")}</h2>
      {current.can_offer && (
        <div className="flex items-start justify-between gap-4">
          <label htmlFor={`sales-enable-${entryUuid}`}>
            <span className="block font-medium">{t("sales.forSale")}</span>
            <span className="block text-muted-foreground">{t("sales.forSaleHint")}</span>
          </label>
          <Switch id={`sales-enable-${entryUuid}`} checked={draft !== null} disabled={busy} onCheckedChange={toggle} />
        </div>
      )}

      {canEdit && !current.can_offer && <p className="text-muted-foreground">{t("sales.cantOffer")}</p>}
      {current.is_public && (draft || current.can_offer) && <p className="text-muted-foreground">{t("sales.publicHint")}</p>}
      {kits.length > 0 && (
        <p className="break-words">
          {t("sales.kits.partOf")}{" "}
          {kits.map((kit, index) => (
            <span key={kit.id}>{index > 0 && ", "}<Link to={`/app/sales#kit-${kit.id}`} className="font-medium underline underline-offset-4 hover:text-primary">{kit.name}</Link></span>
          ))}
        </p>
      )}

      {offer && !current.can_offer && (
        <div className="grid gap-1">
          <p>{t("sales.offeredFor", { price: priceLabel(offer, current.currency, t, i18n.language) })}</p>
          <p>{t("sales.summary", { forSale: offer.pieces_for_sale, quantity: current.quantity, rest: Math.max(current.quantity - offer.pieces_for_sale, 0) })}</p>
          <NoteText kind="visitors" text={offer.note} />
          <NoteText kind="internal" text={offer.internal_note} />
        </div>
      )}
      {draft && current.can_offer && (
        <form className="grid gap-4" onSubmit={save}>
          <PriceFields draft={draft} currency={current.currency} disabled={busy} onChange={change} />
          {(kits.length > 0 || draft.onlyInKits) && (
            <label className="grid gap-1.5 font-medium">
              {t("sales.kits.selling")}
              <select className={selectClass} value={String(draft.onlyInKits)} disabled={busy} onChange={(event) => change({ onlyInKits: event.target.value === "true" })}>
                <option value="false">{t("sales.kits.alsoAlone")}</option>
                <option value="true">{t("sales.kits.onlyInKits")}</option>
              </select>
              {draft.onlyInKits && (
                <span className="font-normal text-muted-foreground">
                  {t(kits.some((kit) => kit.is_offered) ? "sales.kits.onlyInKitsHint" : "sales.kits.noKitOffered")}
                </span>
              )}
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
          <NoteField kind="visitors" className="font-medium" value={draft.note} disabled={busy} placeholder={t("sales.notePlaceholder")} onChange={(note) => change({ note })} />
          <NoteField kind="internal" className="font-medium" value={draft.internalNote} disabled={busy} placeholder={t("sales.internalNotePlaceholder")} onChange={(internalNote) => change({ internalNote })} />
          <p>
            {t("sales.summary", { forSale, quantity: current.quantity, rest: Math.max(current.quantity - forSale, 0) })}
            {forSale === 0 && <span className="block text-muted-foreground">{t("sales.paused")}</span>}
          </p>
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={busy || !unsaved}>{busy ? t("sales.saving") : t("sales.save")}</Button>
            {offer && <Button type="button" variant="outline" disabled={busy || unsaved || offer.only_in_kits || offer.sellable_pieces === 0} onClick={() => setSelling(true)}>{t("sales.sell")}</Button>}
            {offer && <Button type="button" variant="outline" disabled={busy || unsaved || offer.only_in_kits || offer.unheld_pieces === 0} onClick={() => setHolding(true)}>{t("sales.hold")}</Button>}
          </div>
          {offer && !unsaved && offer.sellable_pieces < offer.unheld_pieces && <p>{t("sales.lentOut", { count: offer.sellable_pieces })}</p>}
          {!offer && <p className="text-muted-foreground">{t("sales.notSavedYet")}</p>}
          {offer && !unsaved && <p className="text-muted-foreground">{t("sales.offeredFor", { price: priceLabel(offer, current.currency, t, i18n.language) })}</p>}
        </form>
      )}
      {draft && current.can_offer && <OfferPhotos entryUuid={entryUuid} />}
      {offer && <HoldList offer={offer} busy={busy || unsaved} readOnly={!current.can_offer} onSell={setSelling} onRelease={(hold) => void release(hold)} />}

      {sale && (
        <p className="border-t pt-3 text-muted-foreground">
          {t(`${sale.kit_id === null ? "sales" : "sales.kits"}.${current.offer?.ended_at ? "soldOut" : "lastSale"}`, {
            count: sale.quantity,
            name: sale.entry_name,
            date: new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium" }).format(new Date(sale.sold_at)),
            price: paidLabel(sale.price, sale.currency, t, i18n.language),
          })}
        </p>
      )}
      {error && <p role="alert" className="text-destructive">{error}</p>}
      {selling && offer && (
        <SellDialog
          target={selling === true ? `entries/${entryUuid}` : `holds/${selling.id}`}
          offer={offer} hold={selling === true ? undefined : selling} kits={kits} currency={current.currency} internalNote={offer.internal_note}
          onSold={handleChanged} onClose={() => setSelling(false)}
        />
      )}
      {holding && offer && <HoldDialog offer={offer} internalNote={offer.internal_note} hold={(data) => salesApi.hold(entryUuid, data)} onHeld={handleChanged} onClose={() => setHolding(false)} />}
    </section>
  )
}
