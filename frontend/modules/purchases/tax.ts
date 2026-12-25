import type { CommercialFields } from "./api"
import { fromCents, toCents } from "./money"

/** Net amount and tax rate of a line, as they are typed. Empty means that nobody said it, which isn't the same as 0. */
export type TaxDraft = { net: string; rate: string }
export const noTax: TaxDraft = { net: "", rate: "" }

export const noCommercialFields: CommercialFields = {
  invoice_number: "", invoice_date: null, postage_tax_rate: null, postage_net: null, discount_tax_rate: null, discount_net: null,
}

/** The shortest rate that leads from the net amount to the gross one, because both are rounded to the cent. */
function rateBetween(net: number, gross: number) {
  const exact = (gross / net - 1) * 100
  for (const digits of [0, 1, 2]) {
    const rate = Number(exact.toFixed(digits))
    if (grossOf(net, rate) === gross) return rate
  }
  return Number(exact.toFixed(2))
}

const grossOf = (net: number, rate: number) => Math.round(net * (100 + rate) / 100)

export type TaxHint = { kind: "gross" | "net" | "rate"; value: string } | { kind: "mismatch"; value: string } | null

/**
 * What the form says about gross, net and rate: the missing one if the other two are known, or that they don't match.
 * It only suggests. Invoices round differently, so what is typed always stays.
 */
export function taxHint(gross: number | null, { net, rate }: TaxDraft): TaxHint {
  const netCents = net === "" ? null : toCents(net)
  const percent = rate === "" ? null : Number(rate)
  if (gross !== null && netCents !== null && percent !== null) {
    const expected = grossOf(netCents, percent)
    // A cent more or less is rounding.
    return Math.abs(expected - gross) > 1 ? { kind: "mismatch", value: fromCents(expected) } : null
  }
  if (gross !== null && percent !== null) return { kind: "net", value: fromCents(Math.round(gross * 100 / (100 + percent))) }
  if (netCents !== null && percent !== null) return { kind: "gross", value: fromCents(grossOf(netCents, percent)) }
  if (gross !== null && netCents !== null && netCents > 0 && gross >= netCents) {
    const found = rateBetween(netCents, gross)
    return found <= 100 ? { kind: "rate", value: String(found) } : null
  }
  return null
}

export const emptyToNull = (value: string | null) => value === "" ? null : value

/** The line's part for the API. */
export const toTaxFields = ({ net, rate }: TaxDraft) => ({ net_amount: emptyToNull(net), tax_rate: emptyToNull(rate) })
