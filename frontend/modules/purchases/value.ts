import type { TFunction } from "i18next"

import type { ArticleValue, Money, ValueNote } from "./api"
import { formatMoney } from "./money"

/** "€138.00 + $40.00": sums in several currencies stay next to each other. */
export function formatSums(sums: Money[], language: string) {
  return sums.map(({ amount, currency }) => formatMoney(amount, currency, language)).join(" + ")
}

/** The notes below a total, in this order. Whether a replacement value is missing only matters once there are some. */
export function shownNotes(notes: Record<ValueNote, number>, withReplacement: boolean) {
  const order: ValueNote[] = ["without_price", "at_least", "estimated", "without_shares"]
  if (withReplacement) order.push("without_replacement")
  return order.filter((note) => notes[note] > 0)
}

/** Where the value of an article comes from, in short sentences. */
export function valueDetails({ stock, own, unknown, prices, purchase, notes }: ArticleValue, t: TFunction, language: string) {
  if (stock === 0) return [t("purchases.value.article.notInStock")]
  if (purchase.length === 0) return [t("purchases.value.article.noPrice")]
  const details: string[] = []
  const average = prices && formatMoney(prices.average, prices.currency, language)
  if (own >= stock) details.push(t("purchases.value.article.ownPrices", { count: stock }))
  else if (own > 0) details.push(average ? t("purchases.value.article.someOwn", { count: own, stock, price: average }) : t("purchases.value.article.inStock", { count: stock }))
  else details.push(t("purchases.value.article.each", { count: stock, price: average }))
  if (unknown > 0) details.push(t("purchases.value.article.unknown", { count: unknown }))
  if (purchase.length > 1) details.push(t("purchases.value.article.currencies"))
  if (prices && notes.includes("estimated")) details.push(t("purchases.value.article.estimated", { count: prices.known }))
  if (notes.includes("without_shares")) details.push(t("purchases.value.article.withoutShares"))
  return details
}
