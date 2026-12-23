import type { TFunction } from "i18next"

import { formatDay, today } from "./money"

/** A warranty as it is typed: a number of months or the last day. */
export type WarrantyDraft = { unit: "months" | "date"; value: string }

/** The same day some months later, or the last day of a shorter month. */
function addMonths(day: string, months: number) {
  const [year, month, date] = day.split("-").map(Number)
  const lastDay = new Date(Date.UTC(year, month + months, 0))
  lastDay.setUTCDate(Math.min(date, lastDay.getUTCDate()))
  return lastDay.toISOString().slice(0, 10)
}

/** The last day of the warranty, or null if there is none or the date of the purchase is missing. */
export function warrantyEnd({ unit, value }: WarrantyDraft, purchasedOn: string | null) {
  if (unit === "date") return value || null
  const months = Number(value)
  return purchasedOn && Number.isInteger(months) && months > 0 && months <= 1200 ? addMonths(purchasedOn, months) : null
}

export function warrantyText(t: TFunction, until: string, language: string) {
  return t(until < today() ? "purchases.warranty.ended" : "purchases.warranty.until", { date: formatDay(until, language) })
}
