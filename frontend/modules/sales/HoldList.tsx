import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"

import type { Hold, Offer } from "./api"

type Props = {
  offer: Pick<Offer, "pieces_for_sale" | "holds">
  busy: boolean
  onSell: (hold: Hold) => void
  onRelease: (hold: Hold) => void
}

/** The held pieces of an offer, to sell or release them. */
export default function HoldList({ offer, busy, onSell, onRelease }: Props) {
  const { t, i18n } = useTranslation()
  if (offer.holds.length === 0) return null
  const date = new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium" })
  const held = offer.holds.reduce((sum, hold) => sum + hold.quantity, 0)
  return (
    <div className="grid w-full gap-1">
      <ul className="grid gap-2">
        {offer.holds.map((hold) => (
          <li key={hold.id} className="flex flex-wrap items-center gap-2 rounded-lg bg-muted/40 px-3 py-2">
            <div className="min-w-0 flex-1 basis-40">
              <p className="break-words font-medium">{t("sales.held", { count: hold.quantity })}{hold.note && `: ${hold.note}`}</p>
              <p className="text-muted-foreground">
                {hold.held_by
                  ? t("sales.heldSinceBy", { date: date.format(new Date(hold.created_at)), name: hold.held_by })
                  : t("sales.heldSince", { date: date.format(new Date(hold.created_at)) })}
              </p>
            </div>
            <div className="flex gap-2">
              <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => onSell(hold)}>{t("sales.holdSold")}</Button>
              <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => onRelease(hold)}>{t("sales.release")}</Button>
            </div>
          </li>
        ))}
      </ul>
      {held > offer.pieces_for_sale && <p>{t("sales.tooManyHeld", { held, count: offer.pieces_for_sale })}</p>}
    </div>
  )
}
