import type { TFunction } from "i18next"

import { ApiError, deleteData, fetchData, patchData, postData, putData } from "@/utils/api/base"

export type StockMode = "keep" | "fixed"

export type OfferInput = {
  // Per piece, as a decimal text. "0.00" means to give away, null that buyers make an offer.
  price: string | null
  negotiable: boolean
  note: string
  stock_mode: StockMode
  // The pieces to keep, or the pieces for sale with the mode "fixed".
  stock_number: number
}

/** Pieces that are kept for a buyer until they are sold or released. */
export type Hold = { id: number; quantity: number; note: string; held_by: string; created_at: string }

export type Offer = OfferInput & {
  pieces_for_sale: number
  // Fewer than for sale while pieces are held, lent out or reserved.
  sellable_pieces: number
  holds: Hold[]
  // Set when a sale took the last piece.
  ended_at: string | null
  created_at: string
}

export type ListedOffer = Offer & { entry: string; entry_name: string; image: string | null; quantity: number }

export type Sale = {
  id: number
  entry: string | null
  entry_name: string
  quantity: number
  price: string
  currency: string
  sold_at: string
  // Whether undoing it can put the pieces back.
  can_restore: boolean
}

export type EntrySales = {
  inventory: string
  // Empty until one is chosen for the inventory.
  currency: string
  quantity: number
  offer: Offer | null
  last_sale: Sale | null
}

const base = "/api/sales/"

export const salesApi = {
  entry: (entry: string) => fetchData<EntrySales>(`${base}entries/${entry}/`),
  offer: (entry: string, offer: OfferInput) => putData<EntrySales>(`${base}entries/${entry}/`, offer),
  withdraw: (entry: string) => deleteData<void>(`${base}entries/${entry}/`),
  sell: (entry: string, sale: { quantity: number; price: string }) => postData<Sale>(`${base}entries/${entry}/sell/`, sale),
  hold: (entry: string, hold: { quantity: number; note: string }) => postData<Hold>(`${base}entries/${entry}/holds/`, hold),
  release: (hold: number) => deleteData<void>(`${base}holds/${hold}/`),
  sellHold: (hold: number, sale: { quantity: number; price: string }) => postData<Sale>(`${base}holds/${hold}/sell/`, sale),
  undo: (sale: number) => postData<void>(`${base}sales/${sale}/undo/`),
  settings: (inventory: string) => fetchData<{ currency: string }>(`${base}inventories/${inventory}/`),
  setCurrency: (inventory: string, currency: string) =>
    patchData<{ currency: string }>(`${base}inventories/${inventory}/`, { currency }),
  offers: (inventory: string) => fetchData<ListedOffer[]>(`${base}inventories/${inventory}/offers/`),
  sales: (inventory: string) => fetchData<Sale[]>(`${base}inventories/${inventory}/sales/`),
}

/** The pieces for sale that aren't held. Some of them can be lent out. */
export function unheldPieces(offer: Pick<Offer, "pieces_for_sale" | "holds">) {
  return Math.max(offer.pieces_for_sale - offer.holds.reduce((sum, hold) => sum + hold.quantity, 0), 0)
}

/** The translated text for an error of the sales API, by its code; otherwise the given fallback. */
export function salesErrorMessage(error: unknown, t: TFunction, fallbackKey: string) {
  if (error instanceof ApiError && error.payload && typeof error.payload === "object") {
    const { code, params } = error.payload as { code?: unknown; params?: Record<string, unknown> }
    if (typeof code === "string") return t(`sales.errors.${code}`, { ...params, defaultValue: t(fallbackKey) })
  }
  return t(fallbackKey)
}
