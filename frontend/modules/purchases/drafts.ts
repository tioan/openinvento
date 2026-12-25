import type { CommercialFields, EntryOption, LineKind, NewLine, NewLinePiece, PieceName, PurchaseFields } from "./api"
import { fromCents, toCents } from "./money"
import { emptyToNull, noTax, toTaxFields, type TaxDraft } from "./tax"
import { warrantyEnd, type WarrantyDraft } from "./warranty"

/** A piece of a line: a recorded one, or a new one without an id. */
export type PieceDraft = { key: string; piece: string | null; serial_number: string; note: string; gone: boolean; warranty: string }

/** What is typed into the fields for a new piece, but not added yet. */
export type TypedPiece = { number: string; note: string }

export const NOTHING_TYPED: TypedPiece = { number: "", note: "" }

/** A line of the form. Numbers stay texts until it is sent, so half-typed ones aren't changed. */
export type LineDraft = {
  key: number
  kind: LineKind
  entry: string
  name: string
  parent: string
  category: string
  quantity: string
  // The receipt may show the price for all pieces or for one; the other one is calculated.
  priceFor: "line" | "piece"
  price: string
  priceUnknown: boolean
  pieces: PieceDraft[]
  typedPiece: TypedPiece
  warranty: WarrantyDraft
  // The warranty comes from the article and not from the member.
  warrantyFilled: boolean
  // Only sent in commercial inventories.
  tax: TaxDraft
}

let lastKey = 0

export function newLine(changes: Partial<LineDraft> = {}): LineDraft {
  lastKey += 1
  return {
    key: lastKey, kind: "new", entry: "", name: "", parent: "", category: "", quantity: "1", priceFor: "line", price: "",
    priceUnknown: false, pieces: [], typedPiece: NOTHING_TYPED, warranty: { unit: "months", value: "" }, warrantyFilled: false, tax: noTax, ...changes,
  }
}

/** What all pieces of the line cost, in cents; null if that isn't known (yet). */
export function lineCents(line: LineDraft) {
  if (line.priceUnknown || line.price === "") return null
  return toCents(line.price) * (line.priceFor === "piece" ? Number(line.quantity) || 0 : 1)
}

export function isComplete(line: LineDraft) {
  return line.kind === "new" ? line.name.trim() !== "" : line.entry !== ""
}

export function toNewPieces(pieces: PieceDraft[]): NewLinePiece[] {
  return pieces.map(({ piece, serial_number, note, warranty }) => ({
    ...(piece ? { piece } : { serial_number, note }), warranty_until: warranty || null,
  }))
}

/** The number or note that would be lost on saving, or "". With all pieces recorded the fields are hidden. */
export function notAddedYet({ number, note }: TypedPiece, pieces: PieceDraft[], max: number) {
  return pieces.length < max ? number.trim() || note.trim() : ""
}

/** Months of warranty the member has typed, but no date to count them from. */
export function lacksWarrantyDate(line: LineDraft, purchasedOn: string | null) {
  return !line.warrantyFilled && line.warranty.value !== "" && warrantyEnd(line.warranty, purchasedOn) === null
}

export function toNewLine(line: LineDraft, purchasedOn: string | null, commercial: boolean): NewLine {
  const cents = lineCents(line)
  const common = {
    kind: line.kind, quantity: Number(line.quantity), amount: cents === null ? null : fromCents(cents),
    warranty_until: warrantyEnd(line.warranty, purchasedOn), pieces: toNewPieces(line.pieces),
    // The form has said that the number in the field of the article becomes a piece too.
    take_field: line.kind !== "new" && line.pieces.length > 0,
    ...(commercial ? toTaxFields(line.tax) : {}),
  }
  return line.kind === "new"
    ? { ...common, article: { name: line.name.trim(), parent: line.parent || null, category: line.category || null } }
    : { ...common, entry: line.entry }
}

/** The fields as the API wants them: an empty amount is none. */
export function cleanFields(fields: PurchaseFields): PurchaseFields {
  return {
    ...fields, shop: fields.shop.trim(), purchased_on: fields.purchased_on || null, order_number: fields.order_number.trim(),
    postage: fields.postage || "0", discount: fields.discount || "0", note: fields.note.trim(),
  }
}

/** The same for the fields that only commercial inventories have. Of an amount that isn't there, nothing is stated. */
export function cleanCommercial(commercial: CommercialFields, fields: PurchaseFields): CommercialFields {
  const [postage, discount] = [toCents(fields.postage) > 0, toCents(fields.discount) > 0]
  return {
    invoice_number: commercial.invoice_number.trim(), invoice_date: commercial.invoice_date || null,
    postage_tax_rate: postage ? emptyToNull(commercial.postage_tax_rate) : null, postage_net: postage ? emptyToNull(commercial.postage_net) : null,
    discount_tax_rate: discount ? emptyToNull(commercial.discount_tax_rate) : null, discount_net: discount ? emptyToNull(commercial.discount_net) : null,
  }
}

/** The total of the receipt in cents, or null while a price is missing. */
export function totalCents(amounts: (number | null)[], fields: Pick<PurchaseFields, "postage" | "discount">) {
  if (amounts.length === 0 || amounts.includes(null)) return null
  return amounts.reduce<number>((sum, amount) => sum + (amount ?? 0), 0) + toCents(fields.postage) - toCents(fields.discount)
}

/** Places with everything they are in, like "Garage › Shelf 1 › Box". */
export function placeOptions(entries: EntryOption[]) {
  const byId = new Map(entries.map((entry) => [entry.uuid, entry]))
  const path = (entry: EntryOption) => {
    const names: string[] = []
    const seen = new Set<string>()
    for (let current: EntryOption | undefined = entry; current && !seen.has(current.uuid); current = current.parent ? byId.get(current.parent) : undefined) {
      seen.add(current.uuid)
      names.unshift(current.name)
    }
    return names.join(" › ")
  }
  return entries.filter(({ type }) => type !== "article")
    .map((entry) => ({ uuid: entry.uuid, label: path(entry) }))
    .sort((a, b) => a.label.localeCompare(b.label))
}

/** The pieces of the purchase, if all of them have to go. Otherwise nobody but the member knows which ones. */
export function suggestedPieces(pieces: PieceName[], bought: Set<string>, count: number) {
  const own = pieces.map(({ uuid }) => uuid).filter((uuid) => bought.has(uuid))
  return own.length <= count ? own : []
}
