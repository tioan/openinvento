import type { TFunction } from "i18next"

import type { Offer } from "./api"

export function formatMoney(amount: number, currency: string, language: string) {
  if (!currency) return new Intl.NumberFormat(language, { minimumFractionDigits: 2 }).format(amount)
  return new Intl.NumberFormat(language, { style: "currency", currency }).format(amount)
}

/** "€40.00 negotiable", "Make an offer" or "To give away". */
export function priceLabel(offer: Pick<Offer, "price" | "negotiable">, currency: string, t: TFunction, language: string) {
  if (offer.price === null) return t("sales.makeOffer")
  const price = Number(offer.price)
  if (price === 0) return t("sales.giveAway")
  const amount = formatMoney(price, currency, language)
  return offer.negotiable ? t("sales.negotiablePrice", { price: amount }) : amount
}

/** What was paid for each piece. */
export function paidLabel(price: string, currency: string, t: TFunction, language: string) {
  const amount = Number(price)
  return amount === 0 ? t("sales.givenAway") : t("sales.each", { price: formatMoney(amount, currency, language) })
}

/** The currencies the browser knows, with their names in the current language, sorted by code. */
export function currencyChoices(language: string) {
  const names = new Intl.DisplayNames([language], { type: "currency" })
  return Intl.supportedValuesOf("currency").map((code) => ({ code, label: `${code} – ${names.of(code) ?? code}` }))
}
