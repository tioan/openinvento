import type { TFunction } from "i18next"

import type { PurchaseRequestItem, RequestState, RequestStatusItem } from "./api"
import { formatMoney } from "./prices"

export const itemName = ({ entry_name, quantity }: Pick<RequestStatusItem, "entry_name" | "quantity">) =>
  quantity > 1 ? `${entry_name} × ${quantity}` : entry_name

/** Whether an item of an open request can be held now, as many as were asked for. */
export const canHold = (item: PurchaseRequestItem) => item.state === "open" && (item.available ?? 0) >= item.quantity

export const listNames = (language: string, names: string[]) => new Intl.ListFormat(language).format(names)

/** The state to show for a whole request: "partly" if some of its items were declined. */
export function requestState({ state, items }: { state: RequestState; items: { state: RequestState }[] }) {
  return state === "held" && items.some((item) => item.state === "declined") ? "partly" as const : state
}

/** "€4.50 each", or "Offer: €4.50 (asking price €5.00)" if the visitor named another amount. */
export function itemPrice({ asking_price, amount, currency, quantity }: RequestStatusItem, t: TFunction, language: string) {
  const money = (price: string) => {
    const text = formatMoney(Number(price), currency, language)
    return quantity > 1 ? t("sales.each", { price: text }) : text
  }
  if (asking_price !== null && Number(asking_price) === 0) return t("sales.giveAway")
  if (amount === null) return asking_price === null ? "" : money(asking_price)
  if (asking_price === null) return t("sales.requests.offer", { price: money(amount) })
  return Number(amount) === Number(asking_price)
    ? money(asking_price)
    : t("sales.requests.offerInstead", { price: money(amount), asking: money(asking_price) })
}
