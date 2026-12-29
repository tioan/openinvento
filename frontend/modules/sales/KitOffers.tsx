import { useEffect, useRef, useState } from "react"
import { useTranslation } from "react-i18next"
import { Link, useLocation } from "react-router"
import { PackageOpenIcon } from "lucide-react"

import { askConfirm } from "@/components/confirm/confirm"
import { NoteText } from "@/components/notes"
import { Button } from "@/components/ui/button"

import { salesApi, type Hold, type ListedKit, type ViewTotals } from "./api"
import HoldDialog from "./HoldDialog"
import HoldList from "./HoldList"
import KitOfferDialog from "./KitOfferDialog"
import { priceLabel } from "./prices"
import { hasKitSection, isOffered, type OfferedKit } from "./sections"
import SellDialog from "./SellDialog"
import { selectClass } from "./styles"
import ViewCount from "./ViewCount"

type Props = {
  inventory: string
  kits: ListedKit[]
  // Missing while views aren't counted.
  views?: ViewTotals["kits"]
  currency: string
  busy: boolean
  canOffer: boolean
  // Do something and load everything again.
  run: (action: () => Promise<unknown>, fallbackKey: string) => void
}

/** The kits that are for sale, and offering another one. Not there while the inventory has no kits. */
export default function KitOffers({ inventory, kits, views, currency, busy, canOffer, run }: Props) {
  const { t, i18n } = useTranslation()
  const { hash } = useLocation()
  // The page of an article links to its kits, also to those that aren't for sale yet.
  const [picked, setPicked] = useState(() => kits.some((kit) => `#kit-${kit.id}` === hash && !kit.has_box) ? hash.slice("#kit-".length) : "")
  const [editing, setEditing] = useState<ListedKit | null>(null)
  const [selling, setSelling] = useState<{ kit: OfferedKit; hold?: Hold } | null>(null)
  const [holding, setHolding] = useState<OfferedKit | null>(null)

  const linked = useRef<HTMLElement | null>(null)
  useEffect(() => { linked.current?.scrollIntoView({ block: "center" }) }, [hash])

  const offered = kits.filter(isOffered)
  const others = kits.filter((kit) => !isOffered(kit))

  if (!hasKitSection(kits, canOffer)) return null

  function done() {
    setEditing(null)
    setSelling(null)
    setHolding(null)
    setPicked("")
    run(async () => undefined, "sales.errors.load")
  }

  async function release(hold: Hold) {
    if (!await askConfirm({
      title: t("sales.kits.releaseQuestion.title"),
      text: t("sales.kits.releaseQuestion.text"),
      action: t("sales.release"),
    })) return
    run(() => salesApi.release(hold.id), "sales.errors.save")
  }

  async function withdraw(kit: ListedKit) {
    // With a held kit the server refuses, and says so.
    if (!kit.offer?.holds.length && !await askConfirm({
      title: t("sales.kits.withdrawQuestion.title"),
      text: t("sales.kits.withdrawQuestion.text", { name: kit.name }),
      action: t("sales.kits.withdraw"),
      destructive: true,
    })) return
    run(() => salesApi.withdrawKit(kit.id), "sales.errors.save")
  }

  return (
    <section className="grid gap-3" aria-labelledby="sales-kits">
      <h2 id="sales-kits" className="sr-only">{t("sales.kits.offers")}</h2>
      <p className="text-muted-foreground">{t("sales.kits.hint")}</p>
      {offered.length > 0 && (
        <ul className="grid gap-2">
          {offered.map((kit) => (
            <li key={kit.id} id={`kit-${kit.id}`} ref={(element) => { if (hash === `#kit-${kit.id}`) linked.current = element }} className="flex flex-wrap items-center gap-3 rounded-xl border bg-card p-3">
              <span className="grid size-12 shrink-0 place-items-center rounded-lg bg-muted/40"><PackageOpenIcon className="size-5 text-muted-foreground" /></span>
              <div className="min-w-0 flex-1 basis-40">
                <p className="break-words font-medium">{kit.name}</p>
                <p>{priceLabel(kit.offer, currency, t, i18n.language)}</p>
                {kit.items.length > 0 && (
                  <p className="break-words text-muted-foreground">
                    {kit.items.map((item, index) => (
                      <span key={item.entry}>
                        {index > 0 && ", "}
                        <Link to={`/app/articles/${item.entry}`} className="hover:text-primary">{item.entry_name}</Link>
                        {item.quantity > 1 && ` × ${item.quantity}`}
                      </span>
                    ))}
                  </p>
                )}
                {kit.exists && !kit.has_box && (
                  <p className="text-muted-foreground">
                    {kit.offer.pieces_for_sale > 0 ? t("sales.kits.countForSale", { count: kit.offer.pieces_for_sale }) : t("sales.nothingLeft")}
                  </p>
                )}
                {!kit.exists && <p>{t("sales.kits.gone")}</p>}
                {kit.has_box && <p>{t("sales.kits.boxHint")}</p>}
                {kit.short.length > 0 && !kit.has_box && <p>{t("sales.kits.short", { items: kit.short.join(", ") })}</p>}
                {kit.offer.sellable_pieces < kit.offer.unheld_pieces && <p className="text-muted-foreground">{t("sales.kits.lentOut", { count: kit.offer.sellable_pieces })}</p>}
                <NoteText kind="internal" clamp className="text-muted-foreground" text={kit.offer.internal_note} />
                {views && <ViewCount numbers={views[kit.id]} />}
              </div>
              {canOffer && <div className="flex flex-wrap gap-2">
                <Button type="button" variant="outline" disabled={busy || kit.offer.sellable_pieces === 0} aria-label={t("sales.sellTitle", { name: kit.name })} onClick={() => setSelling({ kit })}>{t("sales.sell")}</Button>
                <Button type="button" variant="outline" disabled={busy || kit.offer.unheld_pieces === 0} aria-label={t("sales.kits.holdTitle", { name: kit.name })} onClick={() => setHolding(kit)}>{t("sales.kits.hold")}</Button>
                {kit.exists && !kit.has_box && <Button type="button" variant="ghost" disabled={busy} aria-label={t("sales.kits.editTitle", { name: kit.name })} onClick={() => setEditing(kit)}>{t("sales.kits.edit")}</Button>}
                <Button type="button" variant="ghost" disabled={busy} aria-label={`${t("sales.kits.withdraw")}: ${kit.name}`} onClick={() => void withdraw(kit)}>{t("sales.kits.withdraw")}</Button>
              </div>}
              <HoldList group="sales.kits" offer={kit.offer} busy={busy} readOnly={!canOffer} onSell={(hold) => setSelling({ kit, hold })} onRelease={(hold) => void release(hold)} />
            </li>
          ))}
        </ul>
      )}
      {canOffer && others.length > 0 && (
        <div ref={(element) => { if (others.some((kit) => hash === `#kit-${kit.id}`)) linked.current = element }} className="grid gap-1.5">
          <div className="flex flex-wrap gap-2">
            <select className={`${selectClass} max-w-sm flex-1 basis-48`} aria-label={t("sales.kits.choose")} value={picked} disabled={busy} onChange={(event) => setPicked(event.target.value)}>
              <option value="">{t("sales.kits.choose")}</option>
              {others.map((kit) => (
                <option key={kit.id} value={kit.id} disabled={kit.has_box}>{kit.has_box ? t("sales.kits.withBox", { name: kit.name }) : kit.name}</option>
              ))}
            </select>
            <Button type="button" variant="outline" disabled={busy || !picked} onClick={() => setEditing(others.find((kit) => String(kit.id) === picked) ?? null)}>{t("sales.kits.offer")}</Button>
          </div>
          {others.some((kit) => kit.has_box) && <p className="text-muted-foreground">{t("sales.kits.boxHint")}</p>}
        </div>
      )}

      {editing && <KitOfferDialog kit={editing} inventory={inventory} currency={currency} onSaved={done} onClose={() => setEditing(null)} />}
      {selling && (
        <SellDialog
          target={selling.hold ? `holds/${selling.hold.id}` : `kits/${selling.kit.id}`}
          group="sales.kits" offer={selling.kit.offer} hold={selling.hold} currency={currency} name={selling.kit.name} internalNote={selling.kit.offer.internal_note}
          onSold={done} onClose={() => setSelling(null)}
        />
      )}
      {holding && (
        <HoldDialog group="sales.kits" offer={holding.offer} name={holding.name} internalNote={holding.offer.internal_note} hold={(data) => salesApi.holdKit(holding.id, data)} onHeld={done} onClose={() => setHolding(null)} />
      )}
    </section>
  )
}
