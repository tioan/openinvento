import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import type { Purchase, PurchaseLine } from "./api"
import { TaxSummary } from "./TaxSummary"
import { formatMoney } from "./money"
import { warrantyText } from "./warranty"

/** One line of a saved purchase, with what each piece cost. */
export default function LineSummary({ line, purchase }: { line: PurchaseLine; purchase: Purchase }) {
  const { t, i18n } = useTranslation()
  const money = (amount: string) => formatMoney(amount, purchase.currency, i18n.language)
  // With postage or a discount, the price of a piece isn't simply the amount divided by the pieces.
  const shared = purchase.total !== null && line.share !== line.amount
  return (
    <div className="min-w-0 flex-1 basis-48">
      {line.entry
        ? <Link to={`/app/articles/${line.entry}`} className="font-medium break-words hover:text-primary">{line.entry_name}</Link>
        : <span className="font-medium break-words">{line.entry_name}</span>}
      <p>
        {line.amount === null
          ? t("purchases.line.summaryUnknown", { count: line.quantity })
          : t("purchases.line.summary", { count: line.quantity, price: money(line.amount) })}
      </p>
      <TaxSummary net={line.net_amount} rate={line.tax_rate} currency={purchase.currency} />
      {line.returns.length > 0 ? line.price_per_piece !== null && (
        <p className="text-muted-foreground">{t("purchases.returns.each", { count: line.left, price: money(line.price_per_piece) })}</p>
      ) : line.price_per_piece !== null && (line.quantity > 1 || shared) && (
        <p className="text-muted-foreground">{t(shared ? "purchases.line.eachWithShare" : "purchases.line.each", { count: line.quantity, price: money(line.price_per_piece) })}</p>
      )}
      <p className="text-muted-foreground">
        {line.moved ? t("purchases.line.moved")
          : !line.entry ? t("purchases.line.deleted")
          : line.entry_created ? t("purchases.line.created")
          : line.stock_added > 0 ? t("purchases.line.added")
          : t("purchases.line.documented")}
      </p>
      {line.warranty_until && <p className="text-muted-foreground">{warrantyText(t, line.warranty_until, i18n.language)}</p>}
    </div>
  )
}
