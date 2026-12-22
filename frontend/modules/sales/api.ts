import type { TFunction } from "i18next"

import { ApiError, deleteData, fetchData, patchData, postData, putData } from "@/utils/api/base"

export type StockMode = "keep" | "fixed"

export type PriceInput = {
  // Per piece or kit, as a decimal text. "0.00" means to give away, null that buyers make an offer.
  price: string | null
  negotiable: boolean
}

export type OfferInput = PriceInput & {
  note: string
  stock_mode: StockMode
  // The pieces to keep, or the pieces for sale with the mode "fixed".
  stock_number: number
  // Not sold on its own, only as part of a kit.
  only_in_kits: boolean
}

export type KitOfferInput = PriceInput & { note: string }

/** Pieces or kits that are kept for a buyer until they are sold or released. */
export type Hold = { id: number; quantity: number; note: string; held_by: string; created_at: string }

/** The numbers of an offer: pieces of an article, or whole kits. */
export type Stock = {
  pieces_for_sale: number
  // Those of an article include the ones held as part of a kit.
  held_pieces: number
  unheld_pieces: number
  // Fewer than unheld while pieces are lent out or reserved.
  sellable_pieces: number
  holds: Hold[]
}

type SavedOffer = Stock & {
  // Set when a sale took the last one.
  ended_at: string | null
  created_at: string
}

export type Offer = OfferInput & SavedOffer

/** A kit an article is in. */
export type EntryKit = { id: number; name: string; is_offered: boolean }

export type ListedOffer = Offer & { entry: string; entry_name: string; image: string | null; quantity: number; kits: EntryKit[] }

export type ItemOfKit = { entry: string | null; entry_name: string; quantity: number }

/** A kit of the inventory, offered or not. */
export type ListedKit = {
  id: number
  name: string
  // False if it is gone, but some are still held.
  exists: boolean
  has_box: boolean
  items: ItemOfKit[]
  // The articles without enough pieces for a single kit.
  short: string[]
  offer: (KitOfferInput & SavedOffer) | null
}

export type NewSale = { quantity: number; price: string }
export type NewHold = { quantity: number; note: string }

export type Sale = {
  id: number
  entry: string | null
  // Set for kits, together with the items.
  kit_id: number | null
  entry_name: string
  quantity: number
  price: string
  currency: string
  sold_at: string
  // Whether undoing it can put pieces back.
  can_restore: boolean
  items: ItemOfKit[]
}

export type EntrySales = {
  inventory: string
  // Empty until one is chosen for the inventory.
  currency: string
  quantity: number
  offer: Offer | null
  last_sale: Sale | null
  kits: EntryKit[]
}

const base = "/api/sales/"

export const salesApi = {
  entry: (entry: string) => fetchData<EntrySales>(`${base}entries/${entry}/`),
  offer: (entry: string, offer: OfferInput) => putData<EntrySales>(`${base}entries/${entry}/`, offer),
  withdraw: (entry: string) => deleteData<void>(`${base}entries/${entry}/`),
  sell: (entry: string, sale: NewSale) => postData<Sale>(`${base}entries/${entry}/sell/`, sale),
  hold: (entry: string, hold: NewHold) => postData<Hold>(`${base}entries/${entry}/holds/`, hold),
  kits: (inventory: string) => fetchData<ListedKit[]>(`${base}inventories/${inventory}/kits/`),
  offerKit: (kit: number, offer: KitOfferInput) => putData<ListedKit>(`${base}kits/${kit}/`, offer),
  withdrawKit: (kit: number) => deleteData<void>(`${base}kits/${kit}/`),
  sellKit: (kit: number, sale: NewSale) => postData<Sale>(`${base}kits/${kit}/sell/`, sale),
  holdKit: (kit: number, hold: NewHold) => postData<Hold>(`${base}kits/${kit}/holds/`, hold),
  release: (hold: number) => deleteData<void>(`${base}holds/${hold}/`),
  sellHold: (hold: number, sale: NewSale) => postData<Sale>(`${base}holds/${hold}/sell/`, sale),
  undo: (sale: number) => postData<void>(`${base}sales/${sale}/undo/`),
  settings: (inventory: string) => fetchData<{ currency: string }>(`${base}inventories/${inventory}/`),
  setCurrency: (inventory: string, currency: string) =>
    patchData<{ currency: string }>(`${base}inventories/${inventory}/`, { currency }),
  offers: (inventory: string) => fetchData<ListedOffer[]>(`${base}inventories/${inventory}/offers/`),
  sales: (inventory: string) => fetchData<Sale[]>(`${base}inventories/${inventory}/sales/`),
}

/** Texts about kits are below sales.kits, those about pieces of an article below sales. */
export type TextGroup = "sales" | "sales.kits"

/** The translated text for an error of the sales API, by its code; otherwise the given fallback. */
export function salesErrorMessage(error: unknown, t: TFunction, fallbackKey: string, group: TextGroup = "sales") {
  if (error instanceof ApiError && error.payload && typeof error.payload === "object") {
    const { code, params } = error.payload as { code?: unknown; params?: Record<string, unknown> }
    if (typeof code === "string") return t([`${group}.errors.${code}`, `sales.errors.${code}`], { ...params, defaultValue: t(fallbackKey) })
  }
  return t(fallbackKey)
}
