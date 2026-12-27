import { inventoryToday } from "@/utils/api/inventory"

/** Amounts are texts with a decimal point, as in the API. Calculating happens in whole cents. */
export function toCents(amount: string) {
  return Math.round(Number(amount) * 100)
}

export function fromCents(cents: number) {
  return (cents / 100).toFixed(2)
}

export function formatMoney(amount: string | number, currency: string, language: string) {
  if (!currency) return new Intl.NumberFormat(language, { minimumFractionDigits: 2 }).format(Number(amount))
  return new Intl.NumberFormat(language, { style: "currency", currency }).format(Number(amount))
}

/** A day without a time, like "2026-03-01". It stays that day in every time zone. */
export function formatDay(day: string, language: string) {
  return new Intl.DateTimeFormat(language, { dateStyle: "medium", timeZone: "UTC" }).format(new Date(`${day}T00:00:00Z`))
}

/** Today where the inventory counts its days, by default the selected one, as the API wants it. */
export function today(inventory?: string) {
  return inventoryToday(inventory)
}

/** The currencies the browser knows, with their names in the current language, sorted by code. */
export function currencyChoices(language: string) {
  const names = new Intl.DisplayNames([language], { type: "currency" })
  return Intl.supportedValuesOf("currency").map((code) => ({ code, label: `${code} – ${names.of(code) ?? code}` }))
}
