import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"

import type { Hold, Stock, TextGroup } from "./api"

type Props = {
  offer: Stock
  group?: TextGroup
  busy: boolean
  // For members who can't sell.
  readOnly?: boolean
  onSell: (hold: Hold) => void
  onRelease: (hold: Hold) => void
}

/** What is held of an offer, to sell or release them. */
export default function HoldList({ offer, group = "sales", busy, readOnly = false, onSell, onRelease }: Props) {
  const { t, i18n } = useTranslation()
  if (offer.held_pieces === 0) return null
  const date = new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium" })
  const held = offer.held_pieces
  const heldInKits = held - offer.holds.reduce((sum, hold) => sum + hold.quantity, 0)
  return (
    <div className="grid w-full gap-1">
      <ul className="grid gap-2">
        {offer.holds.map((hold) => (
          <li key={hold.id} className="flex flex-wrap items-center gap-2 rounded-lg bg-muted/40 px-3 py-2">
            <div className="min-w-0 flex-1 basis-40">
              <p className="break-words font-medium">{t(`${group}.held`, { count: hold.quantity })}{hold.note && `: ${hold.note}`}{hold.is_requested && ` (${t("sales.requestedHold")})`}</p>
              <p className="text-muted-foreground">
                {hold.held_by
                  ? t("sales.heldSinceBy", { date: date.format(new Date(hold.created_at)), name: hold.held_by })
                  : t("sales.heldSince", { date: date.format(new Date(hold.created_at)) })}
              </p>
              {hold.is_requested && <p className="text-muted-foreground">{t("sales.requestedHoldHint")}</p>}
            </div>
            {/* Selling or releasing what was requested is up to those who answer requests. */}
            {!readOnly && !hold.is_requested && <div className="flex gap-2">
              <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => onSell(hold)}>{t("sales.holdSold")}</Button>
              <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => onRelease(hold)}>{t("sales.release")}</Button>
            </div>}
          </li>
        ))}
      </ul>
      {heldInKits > 0 && <p className="text-muted-foreground">{t("sales.kits.heldInKits", { count: heldInKits })}</p>}
      {held > offer.pieces_for_sale && <p>{t(`${group}.tooManyHeld`, { held, count: offer.pieces_for_sale })}</p>}
    </div>
  )
}
