import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import { Button } from "@/components/ui/button"
import type { SlotProps } from "@/slots/slot-manager"
import { pieceName } from "@/utils/pieces"

import { purchasesApi, purchasesErrorMessage, type CardLine, type EntryPurchases } from "./api"
import { formatDay, formatMoney } from "./money"
import RecordDialog from "./RecordDialog"
import { warrantyText } from "./warranty"

/** The purchases of an article, shown in the entry-details slot to members who may see them. */
export default function PurchasesCard({ entryUuid, entryType }: SlotProps["entry-details"]) {
  if (entryType !== "article") return null
  // Entry pages stay mounted when navigating to another entry; a new card keeps one entry's state off the next.
  return <ArticlePurchases key={entryUuid} entryUuid={entryUuid} />
}

function ArticlePurchases({ entryUuid }: { entryUuid: string }) {
  const { t, i18n } = useTranslation()
  const [data, setData] = useState<EntryPurchases | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [recording, setRecording] = useState(false)

  useEffect(() => {
    let active = true
    purchasesApi.entry(entryUuid).then((loaded) => {
      if (active) setData(loaded)
    }).catch((err: unknown) => {
      if (active) setError(err)
    })
    return () => { active = false }
  }, [entryUuid])

  function handleClosed(recorded: boolean) {
    setRecording(false)
    if (!recorded) return
    purchasesApi.entry(entryUuid).then((loaded) => {
      setData(loaded)
      setError(null)
    }).catch(setError)
  }

  // Before the answer nobody knows whether there may be a card, so an error doesn't say what failed.
  if (!data?.can_see) return error !== null ? <p role="alert" className="text-sm text-destructive">{t("purchases.errors.card")}</p> : null

  const lines = data.lines ?? []
  return (
    <section className="grid gap-3 rounded-xl border bg-muted/15 p-4 text-sm sm:p-5" aria-labelledby={`purchases-${entryUuid}`}>
      <h2 id={`purchases-${entryUuid}`} className="font-semibold">{t("modules.purchases.name")}</h2>
      {lines.length === 0 ? <p className="text-muted-foreground">{t("purchases.card.none")}</p> : (
        <ul className="divide-y rounded-lg border bg-card">
          {lines.map((line) => (
            <li key={line.id} className="flex flex-wrap items-baseline justify-between gap-x-4 p-3">
              <div className="min-w-0 flex-1 basis-40">
                <Link to={`/app/purchases?purchase=${line.purchase}`} className="font-medium break-words hover:text-primary">{line.shop}</Link>
                <p className="text-muted-foreground">{line.purchased_on ? formatDay(line.purchased_on, i18n.language) : t("purchases.noDate")}</p>
              </div>
              <p>
                {line.left === 0 ? t("purchases.returns.all") : line.price_per_piece === null
                  ? t("purchases.line.summaryUnknown", { count: line.left })
                  : t("purchases.card.pieces", { count: line.left, price: formatMoney(line.price_per_piece, line.currency, i18n.language) })}
              </p>
              {line.left > 0 && line.left < line.quantity && (
                <p className="basis-full text-muted-foreground">{t("purchases.returns.some", { count: line.quantity - line.left })}</p>
              )}
              {line.left > 0 && line.warranty_until && <p className="basis-full text-muted-foreground">{warrantyText(t, line.warranty_until, i18n.language)}</p>}
              <LinePieceNames line={line} />
            </li>
          ))}
        </ul>
      )}
      {lines.some((line) => line.share !== line.amount) && <p className="text-muted-foreground">{t("purchases.card.shareHint")}</p>}
      {data.date_differs && data.article_date && <p>{t("purchases.card.dateDiffers", { date: formatDay(data.article_date, i18n.language) })}</p>}
      {data.warranty_differs && data.article_warranty_months && <p>{t("purchases.card.warrantyDiffers", { count: data.article_warranty_months })}</p>}
      {error !== null && <p role="alert" className="text-destructive">{purchasesErrorMessage(error, t, "purchases.errors.load")}</p>}
      {data.can_record && <Button type="button" variant="outline" className="justify-self-start" onClick={() => setRecording(true)}>{t("purchases.record")}</Button>}
      {recording && (
        <RecordDialog
          inventory={data.inventory} currency={data.currency ?? ""} article={{ uuid: entryUuid, date: data.article_date ?? null }}
          onClose={(purchase) => handleClosed(purchase !== null)}
        />
      )}
    </section>
  )
}

/** The pieces of a line that weren't returned or bought again later. Many of them stay closed. */
function LinePieceNames({ line }: { line: CardLine }) {
  const { t, i18n } = useTranslation()
  const pieces = line.pieces.filter((piece) => piece.returned === null && !piece.bought_again)
  if (pieces.length === 0) return null
  return (
    <details className="basis-full" open={pieces.length <= 5}>
      <summary className="cursor-pointer text-muted-foreground">{t("purchases.pieces.title")}</summary>
      <ul className="mt-1 grid gap-1 border-l-2 pl-3">
        {pieces.map((piece) => (
          <li key={piece.id} className="wrap-anywhere">
            {[
              pieceName(piece), piece.gone && t("articles.pieces.noLongerInStock"),
              piece.warranty_until && warrantyText(t, piece.warranty_until, i18n.language),
            ].filter(Boolean).join(" · ")}
          </li>
        ))}
      </ul>
    </details>
  )
}
