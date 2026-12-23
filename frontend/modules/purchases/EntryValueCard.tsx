import { useState } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"

import { purchasesApi, type ArticleValue } from "./api"
import { formatMoney } from "./money"
import ReplacementDialog from "./ReplacementDialog"
import { useReloading } from "./useReloading"
import { formatSums, valueDetails } from "./value"
import ValueSums from "./ValueSums"

type Props = { entryUuid: string; recorded: number }

/** What an entry is worth: an article itself, and everything that is in it. Nothing for members without access. */
export default function EntryValueCard({ entryUuid, recorded }: Props) {
  const { t } = useTranslation()
  const { data, setData, error } = useReloading(() => purchasesApi.entryValue(entryUuid), recorded)
  const [editing, setEditing] = useState(false)

  // Before the answer nobody knows whether there may be a card, so an error doesn't say what failed.
  if (!data?.can_see || !data.total) return error !== null ? <p role="alert" className="text-sm text-destructive">{t("purchases.errors.card")}</p> : null

  const { article, total, inventory } = data
  return (
    <section className="grid gap-3 rounded-xl border bg-muted/15 p-4 text-sm sm:p-5" aria-labelledby={`value-${entryUuid}`}>
      <h2 id={`value-${entryUuid}`} className="font-semibold">{t("purchases.value.title")}</h2>
      {article && <ArticleSums article={article} />}
      {article && data.can_record && (
        <Button type="button" variant="outline" className="justify-self-start" onClick={() => setEditing(true)}>
          {t(article.replacement ? "purchases.value.editReplacement" : "purchases.value.addReplacement")}
        </Button>
      )}
      {(!article || data.has_contents) && (
        <div className="grid gap-2">
          {article && <h3 className="font-medium">{t("purchases.value.withContents")}</h3>}
          <ValueSums totals={total} inventory={inventory} entry={entryUuid} />
        </div>
      )}
      {editing && article && (
        <ReplacementDialog
          entry={entryUuid} value={article.replacement} currency={data.currency ?? ""}
          onSaved={(saved) => { setData(saved); setEditing(false) }} onClose={() => setEditing(false)}
        />
      )}
      {error !== null && <p role="alert" className="text-destructive">{t("purchases.value.loadError")}</p>}
    </section>
  )
}

function ArticleSums({ article }: { article: ArticleValue }) {
  const { t, i18n } = useTranslation()
  const { purchase, replacement, unknown } = article
  const sums = formatSums(purchase, i18n.language)
  return (
    <dl className="grid gap-2">
      <div>
        <dt className="text-muted-foreground">{t("purchases.value.purchase")}</dt>
        {purchase.length > 0 && <dd className="text-lg font-semibold wrap-anywhere">{unknown > 0 ? t("purchases.value.atLeast", { amount: sums }) : sums}</dd>}
        {valueDetails(article, t, i18n.language).map((detail) => <dd key={detail}>{detail}</dd>)}
      </div>
      {replacement && (
        <div>
          <dt className="text-muted-foreground">{t("purchases.value.replacement")}</dt>
          <dd className="font-medium wrap-anywhere">{formatMoney(replacement.amount, replacement.currency, i18n.language)}</dd>
          <dd>{t("purchases.value.article.replacementEach", { count: article.stock, price: formatMoney(replacement.each, replacement.currency, i18n.language) })}</dd>
        </div>
      )}
    </dl>
  )
}
