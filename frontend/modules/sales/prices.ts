import type { TFunction } from "i18next"

import type { ItemOfKit, PriceInput } from "./api"

export type PriceDraft = { kind: "price" | "offer" | "free"; price: string; negotiable: boolean; currency: string }

export function toPriceDraft(offer: PriceInput | null, currency: string): PriceDraft {
  const price = offer?.price ?? null
  return {
    kind: offer && price === null ? "offer" : offer && Number(price) === 0 ? "free" : "price",
    price: price !== null && Number(price) > 0 ? price : "",
    negotiable: offer?.negotiable ?? false,
    currency,
  }
}

export function toPriceInput(draft: PriceDraft): PriceInput {
  return {
    price: draft.kind === "offer" ? null : draft.kind === "free" ? "0" : draft.price,
    negotiable: draft.kind === "price" && draft.negotiable,
  }
}

export function formatMoney(amount: number, currency: string, language: string) {
  if (!currency) return new Intl.NumberFormat(language, { minimumFractionDigits: 2 }).format(amount)
  return new Intl.NumberFormat(language, { style: "currency", currency }).format(amount)
}

/** "€40.00 negotiable", "Make an offer" or "To give away". */
export function priceLabel(offer: PriceInput, currency: string, t: TFunction, language: string) {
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

/** "Clamp × 2, Saw" */
export function kitContents(items: ItemOfKit[]) {
  return items.map((item) => item.quantity > 1 ? `${item.entry_name} × ${item.quantity}` : item.entry_name).join(", ")
}

/** The currencies the browser knows, with their names in the current language, sorted by code. */
export function currencyChoices(language: string) {
  const names = new Intl.DisplayNames([language], { type: "currency" })
  return Intl.supportedValuesOf("currency").map((code) => ({ code, label: `${code} – ${names.of(code) ?? code}` }))
}
