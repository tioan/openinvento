import type { TFunction } from "i18next"

import type { ArticleCost, Cost } from "./api"
import { formatMoney } from "./prices"

/** "Cost: €64.00 on average", or why there is no amount. */
export function costLabel({ cost, cost_currency, cost_basis }: Cost, t: TFunction, language: string) {
  if (cost === null) return t(cost_basis === "currencies" ? "sales.cost.currencies" : "sales.cost.unknown")
  const amount = formatMoney(Number(cost), cost_currency, language)
  const key = cost_basis === "at_least" ? "atLeast" : cost_basis === "average" ? "average" : "exact"
  return t(`sales.cost.${key}`, { cost: amount })
}

/** "Difference: +€26.00", always with its sign. */
export function differenceLabel(difference: string, currency: string, t: TFunction, language: string) {
  const amount = new Intl.NumberFormat(language, { style: "currency", currency, signDisplay: "exceptZero" }).format(Number(difference))
  return t("sales.cost.difference", { difference: amount })
}

/** Where the cost of an article comes from, in short sentences. */
export function costDetails({ quantity, own, prices, without_shares, cost_basis }: ArticleCost, t: TFunction, language: string) {
  if (cost_basis === "") return []
  const details: string[] = []
  const others = quantity - own
  if (own > 0) details.push(others > 0 ? t("sales.cost.own", { count: own }) : t("sales.cost.onlyOwn", { count: own }))
  if (cost_basis === "at_least") details.push(t("sales.cost.pieceUnknown"))
  if (prices && others > 0) {
    const [average, lowest, highest, last] = [prices.average, prices.lowest, prices.highest, prices.last]
      .map((price) => formatMoney(Number(price), prices.currency, language))
    details.push(prices.lowest === prices.highest
      ? t("sales.cost.each", { price: average })
      : t("sales.cost.eachOnAverage", { average, lowest, highest, last }))
    if (prices.known < prices.bought) details.push(t("sales.cost.basedOn", { count: prices.known, bought: prices.bought }))
  }
  if (without_shares) details.push(t("sales.cost.withoutShares"))
  return details
}
