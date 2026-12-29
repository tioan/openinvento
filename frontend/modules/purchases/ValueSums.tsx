import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import type { ValueTotals } from "./api"
import { formatSums, shownNotes } from "./value"

type Props = {
  totals: ValueTotals
  inventory: string
  /** The entry the totals are for, or none for the whole inventory. */
  entry?: string
}

/** The value of several articles, with everything that is missing in it. Each note links to its articles. */
export default function ValueSums({ totals, inventory, entry }: Props) {
  const { t, i18n } = useTranslation()
  if (totals.articles === 0) return <p className="text-muted-foreground">{t("purchases.value.empty")}</p>
  const { purchase, replacement, notes } = totals
  return (
    <div className="grid gap-2">
      <dl className="grid gap-2">
        <div>
          <dt className="text-muted-foreground">{t("purchases.value.purchase")}</dt>
          <dd className="text-lg font-semibold wrap-anywhere">
            {purchase.length === 0 ? t("purchases.value.unknown")
              : notes.at_least > 0 ? t("purchases.value.atLeast", { amount: formatSums(purchase, i18n.language) })
                : formatSums(purchase, i18n.language)}
          </dd>
        </div>
        {replacement.length > 0 && (
          <div>
            <dt className="text-muted-foreground">{t("purchases.value.replacement")}</dt>
            <dd className="font-medium wrap-anywhere">{formatSums(replacement, i18n.language)}</dd>
          </div>
        )}
      </dl>
      <ul className="grid gap-1">
        {shownNotes(notes, replacement.length > 0).map((note) => (
          <li key={note}>
            <Link to={`/app/purchases?${new URLSearchParams({ note, inventory, ...(entry ? { entry } : {}) })}`} className="text-primary hover:underline">
              {t(`purchases.value.notes.${note}`, { count: notes[note] })}
            </Link>
          </li>
        ))}
      </ul>
    </div>
  )
}
