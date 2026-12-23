import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import { Button } from "@/components/ui/button"

import { purchasesApi, purchasesErrorMessage, type ChangePage, type ChangedValue, type PurchaseChange } from "./api"
import { formatDay } from "./money"
import { errorClass } from "./styles"

// More than this stay closed, for example if a long purchase was deleted.
const OPEN_VALUES = 8
const DAYS = ["purchased_on", "invoice_date", "warranty_until", "returned_on"]
const RATES = ["tax_rate", "postage_tax_rate", "discount_tax_rate"]
const AMOUNTS = ["amount", "net_amount", "postage", "postage_net", "discount", "discount_net", "refund"]

/** The recorded changes of an inventory or of one purchase, the latest first. Nobody can change them. */
export default function ChangeList({ inventory, purchase }: { inventory: string; purchase?: string }) {
  const { t } = useTranslation()
  const [shown, setShown] = useState<{ last: ChangePage; changes: PurchaseChange[] } | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let active = true
    purchasesApi.changes(inventory, purchase).then((page) => {
      if (active) setShown({ last: page, changes: page.changes })
    }).catch((err: unknown) => {
      if (active) setError(err)
    })
    return () => { active = false }
  }, [inventory, purchase])

  async function loadMore() {
    if (!shown) return
    setBusy(true)
    try {
      const page = await purchasesApi.changes(inventory, purchase, shown.last.page + 1)
      // New changes in the meantime move the others to the next page.
      const known = new Set(shown.changes.map(({ id }) => id))
      setShown({ last: page, changes: [...shown.changes, ...page.changes.filter(({ id }) => !known.has(id))] })
      setError(null)
    } catch (err) {
      setError(err)
    }
    setBusy(false)
  }

  return (
    <div className="grid gap-3 text-sm">
      {error !== null && <p role="alert" className={errorClass}>{purchasesErrorMessage(error, t, "purchases.changes.loadError")}</p>}
      {!shown ? error === null && <p className="text-muted-foreground">{t("purchases.loading")}</p>
        : shown.changes.length === 0 ? <p className="text-muted-foreground">{t("purchases.changes.none")}</p> : (
          <ul className="divide-y rounded-xl border bg-card" aria-label={t("purchases.changes.title")}>
            {shown.changes.map((change) => <Change key={change.id} change={change} named={purchase === undefined} />)}
          </ul>
        )}
      {shown && shown.last.page < shown.last.pages && (
        <Button type="button" variant="outline" className="justify-self-center" disabled={busy} onClick={() => void loadMore()}>
          {t("purchases.showMore", { shown: shown.changes.length, count: shown.last.count })}
        </Button>
      )}
    </div>
  )
}

function Change({ change, named }: { change: PurchaseChange; named: boolean }) {
  const { t, i18n } = useTranslation()
  const when = new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(change.created_at))
  const name = [change.shop, change.purchased_on && formatDay(change.purchased_on, i18n.language)].filter(Boolean).join(", ")
  return (
    <li className="grid gap-1 p-3">
      <p className="font-medium">{t(`purchases.changes.actions.${change.action}`)}</p>
      {named && name && (
        <p className="break-words">{change.purchase ? <Link to={`/app/purchases?purchase=${change.purchase}`} className="text-primary hover:underline">{name}</Link> : name}</p>
      )}
      <p className="text-muted-foreground">{t("purchases.changes.by", { when, user: change.user })}</p>
      {change.values.length > 0 && (
        <details open={change.values.length <= OPEN_VALUES}>
          <summary className="cursor-pointer text-muted-foreground">{t("purchases.changes.values", { count: change.values.length })}</summary>
          <dl className="mt-1 grid gap-1.5 border-l-2 pl-3">
            {change.values.map((value) => <Value key={`${value.part} ${value.id} ${value.field}`} value={value} />)}
          </dl>
        </details>
      )}
    </li>
  )
}

function Value({ value: { part, name, field, before, after } }: { value: ChangedValue }) {
  const { t, i18n } = useTranslation()
  const text = (value: string | null) => {
    if (value === null) return t("purchases.changes.nothing")
    if (DAYS.includes(field)) return formatDay(value, i18n.language)
    if (RATES.includes(field)) return `${Number(value).toLocaleString(i18n.language)} %`
    // Without the currency, because that may have changed as well.
    if (AMOUNTS.includes(field)) return Number(value).toLocaleString(i18n.language, { minimumFractionDigits: 2 })
    if (field === "kind") return t(`purchases.settings.kinds.${value}`)
    if (field === "replaced") return t("purchases.changes.yes")
    return value
  }
  // The note and number of pieces can be those of a return or of a recorded piece.
  const label = t(`purchases.changes.fields.${field}`)
  return (
    <div>
      <dt className="text-muted-foreground">{part === "purchase" || !name ? label : t("purchases.changes.ofArticle", { field: label, name })}</dt>
      <dd className="wrap-anywhere whitespace-pre-wrap">{t("purchases.changes.fromTo", { before: text(before), after: text(after) })}</dd>
    </div>
  )
}
