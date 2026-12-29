import type { TFunction } from "i18next"

import type { FilterChoices, FilterValues, ReleasedFilters } from "@/components/filtered-list/filters"
import type { Area } from "@/components/filtered-list/rooms"
import { ApiError, deleteData, fetchData, patchData, postData, putData } from "@/utils/api/base"
import type { Piece } from "@/utils/api/inventory"

export type StockMode = "keep" | "fixed"

export type PriceInput = {
  // Per piece or kit, as a decimal text. "0.00" means to give away, null that buyers make an offer.
  price: string | null
  negotiable: boolean
}

export type OfferInput = PriceInput & {
  // For the visitors of the public page.
  note: string
  // For the members of the inventory only.
  internal_note: string
  stock_mode: StockMode
  // The pieces to keep, or the pieces for sale with the mode "fixed".
  stock_number: number
  // Not sold on its own, only as part of a kit.
  only_in_kits: boolean
}

export type KitOfferInput = PriceInput & Pick<OfferInput, "note" | "internal_note">

/** Pieces or kits that are kept for a buyer until they are sold or released. is_requested: accepted in a PurchaseRequest. */
export type Hold = { id: number; quantity: number; note: string; held_by: string; is_requested: boolean; created_at: string }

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

export type ListedOffer = Offer & FilterValues & { entry: string; entry_name: string; image: string | null; quantity: number; kits: EntryKit[] }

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

/** What is sold: an article, a kit or what is held of one of them. */
export type SaleTarget = `${"entries" | "kits" | "holds"}/${string | number}`

/** An article of a sale that has recorded pieces, to choose those that are sold. */
export type RecordedPieces = {
  entry: string
  entry_name: string
  // For each one that is sold: 1, or the pieces in a kit.
  quantity: number
  pieces: Pick<Piece, "uuid" | "serial_number" | "note">[]
}

export type NewSale = {
  quantity: number
  price: string
  // The recorded ones among what is sold.
  pieces: string[]
}
export type NewHold = { quantity: number; note: string }

/** A recorded piece that was sold, also after it is deleted. */
export type SoldPiece = Pick<Piece, "serial_number" | "note">

/** How a cost was found. Empty: it is unknown. currencies: bought in several, so there is no sum. */
export type CostBasis = "" | "currencies" | "at_least" | "average" | "price" | "piece"

/** What sold pieces had cost together, or null if that is unknown. */
export type Cost = { cost: string | null; cost_currency: string; cost_basis: CostBasis }

/** The cost of an article that is about to be sold, with the prices it was bought for, each for one piece. */
export type ArticleCost = Cost & {
  entry: string
  entry_name: string
  quantity: number
  // How many of them count with their own price instead of the average.
  own: number
  // null if no price is known. known of the bought pieces have a price in this currency.
  prices: { currency: string; average: string; lowest: string; highest: string; last: string; known: number; bought: number } | null
  // Postage and discount couldn't be split in one of the purchases.
  without_shares: boolean
}

/** What a sale would save as its cost. Only members who may see purchases get it. */
export type SaleCost = { can_see: false } | (Cost & { can_see: true; items: ArticleCost[] })

type SavedCost = Cost & {
  // What was paid for all of it minus the cost, or null if one of them isn't exactly known or in another currency.
  difference: string | null
}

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
  items: (ItemOfKit & { pieces: SoldPiece[] })[]
  // Those of a kit are in its items.
  pieces: SoldPiece[]
  // Missing for members who may not see purchases.
} & (SavedCost | { [key in keyof SavedCost]?: undefined })

export type EntrySales = {
  inventory: string
  // Empty until one is chosen for the inventory.
  currency: string
  // Whether visitors see the offer.
  is_public: boolean
  can_offer: boolean
  quantity: number
  offer: Offer | null
  last_sale: Sale | null
  kits: EntryKit[]
}

/** Of an inventory, with its public page. */
export type SalesSettings = ReleasedFilters & {
  currency: string
  // For visitors, above the offers.
  description: string
  members_offer: boolean
  requests_enabled: boolean
  // Every member answers requests, not only the owner.
  members_decide: boolean
  request_retention_days: number
  // Whether views of the public page are counted.
  count_views: boolean
  // What can be released. Only for the owner.
  filter_choices: FilterChoices | null
  owner: { uuid: string; name: string; image: string | null } | null
  is_public: boolean
  // For every member while the page is public, otherwise only for its owner.
  public_token: string | null
  has_public_link: boolean
  // Public collections with something for sale, for links to only their offers. Empty while the page is private.
  collections: { id: string; name: string }[]
  permissions: { is_owner: boolean; can_manage: boolean; can_offer: boolean; can_take_over: boolean; can_decide: boolean }
}

/** Everyone counts as a visitor once a day, so over several days they are added up. */
export type ViewNumbers = Record<"month" | "year", { views: number; visitors: number }>

/** How often the public page, and the photos of its articles (by uuid) and kits (by id), were opened. */
export type ViewTotals = { page: ViewNumbers; offers: Record<string, ViewNumbers>; kits: Record<string, ViewNumbers> }

type PublicState = "available" | "reserved" | "lent_out" | "unavailable"

export type PublicItem = PriceInput & {
  id: string
  name: string
  note: string
  pieces: number
  state: PublicState
}

export type PublicArticle = PublicItem & FilterValues & {
  // The id of one of the areas of the page, or null.
  area: string | null
  // Addresses for photoUrl(), the image of the article first.
  photos: string[]
  // Then there is no price.
  only_in_kits: boolean
  kits: { id: string; name: string }[]
}

export type PublicKit = PublicItem & {
  // offer is the id of the article on the page, or null if it isn't there itself.
  items: { name: string; quantity: number; offer: string | null }[]
}

/** What the request form tells visitors. */
export type PublicRequestInfo = { members_decide: boolean; retention_days: number }

export type PublicSales = {
  // The released areas with something on the page, parents before their children.
  areas: Area[]
  description: string
  currency: string
  photo_cache_days: number
  // Then opening the page and photos is reported to countView().
  counts_views: boolean
  offers: PublicArticle[]
  kits: PublicKit[]
  // Public collections with something of the above; items are ids of offers and kits.
  collections: { id: string; name: string; items: string[] }[]
  // null while visitors can't ask for anything.
  requests: PublicRequestInfo | null
}

export type RequestState = "open" | "held" | "sold" | "released" | "expired" | "declined"

/** What a visitor's private link shows of an article or kit. All prices are per piece or kit. */
export type RequestStatusItem = {
  entry_name: string
  quantity: number
  // At the time of the request, like the price of an offer.
  asking_price: string | null
  // What the visitor offers, or null for the asking price.
  amount: string | null
  currency: string
  state: RequestState
}

/** What a visitor's private link shows. */
export type PurchaseRequestStatus = {
  items: RequestStatusItem[]
  needs_everything: boolean
  state: RequestState
  answer: string
  created_at: string
  retention_days: number
}

export type PurchaseRequestItem = RequestStatusItem & {
  id: number
  entry: string | null
  // Set for a kit instead of the entry.
  kit_id: number | null
  agreed_price: string | null
  // While some of it is held.
  hold: number | null
  held_quantity: number | null
  held_at: string | null
  sold_quantity: number
  // While it waits for an answer: how many are for sale and can be held now. null if it isn't offered any more.
  for_sale: number | null
  available: number | null
}

/** A visitor's request with the contact data, for the people who decide on it. */
export type PurchaseRequest = {
  uuid: string
  items: PurchaseRequestItem[]
  // It can only be accepted as a whole.
  needs_everything: boolean
  name: string
  email: string
  contact: string
  message: string
  created_at: string
  // Finished only once all items are.
  state: RequestState
  answer: string
  decided_at: string | null
}

export type NewPurchaseRequest = Pick<PurchaseRequest, "needs_everything" | "name" | "email" | "contact" | "message"> & {
  // By their id on the public page.
  items: ({ quantity: number; amount: string | null } & ({ offer: string } | { kit: string }))[]
  // Hidden from people; whoever fills it in is a bot.
  homepage: string
}

type ChangedSettings = Partial<Pick<SalesSettings, "currency" | "description" | "members_offer" | "count_views" | "requests_enabled" | "members_decide" | "request_retention_days" | "show_manufacturer" | "public_categories" | "public_tags" | "public_areas">>

const base = "/api/sales/"

export const salesApi = {
  entry: (entry: string) => fetchData<EntrySales>(`${base}entries/${entry}/`),
  offer: (entry: string, offer: OfferInput) => putData<EntrySales>(`${base}entries/${entry}/`, offer),
  withdraw: (entry: string) => deleteData<void>(`${base}entries/${entry}/`),
  recordedPieces: (target: SaleTarget) => fetchData<RecordedPieces[]>(`${base}${target}/sell/`),
  sell: (target: SaleTarget, sale: NewSale) => postData<Sale>(`${base}${target}/sell/`, sale),
  cost: (target: SaleTarget, sale: Omit<NewSale, "price">) => postData<SaleCost>(`${base}${target}/sell/cost/`, sale),
  hold: (entry: string, hold: NewHold) => postData<Hold>(`${base}entries/${entry}/holds/`, hold),
  kits: (inventory: string) => fetchData<ListedKit[]>(`${base}inventories/${inventory}/kits/`),
  offerKit: (kit: number, offer: KitOfferInput) => putData<ListedKit>(`${base}kits/${kit}/`, offer),
  withdrawKit: (kit: number) => deleteData<void>(`${base}kits/${kit}/`),
  holdKit: (kit: number, hold: NewHold) => postData<Hold>(`${base}kits/${kit}/holds/`, hold),
  release: (hold: number) => deleteData<void>(`${base}holds/${hold}/`),
  calculateCost: (sale: number) => postData<Sale>(`${base}sales/${sale}/cost/`),
  undo: (sale: number) => postData<void>(`${base}sales/${sale}/undo/`),
  settings: (inventory: string) => fetchData<SalesSettings>(`${base}inventories/${inventory}/`),
  changeSettings: (inventory: string, changes: ChangedSettings) =>
    patchData<SalesSettings>(`${base}inventories/${inventory}/`, changes),
  publish: (inventory: string) => putData<SalesSettings>(`${base}inventories/${inventory}/public/`, {}),
  unpublish: (inventory: string) => deleteData<SalesSettings>(`${base}inventories/${inventory}/public/`),
  newLink: (inventory: string) => postData<SalesSettings>(`${base}inventories/${inventory}/public/new-link/`),
  transfer: (inventory: string, owner: string) => postData<SalesSettings>(`${base}inventories/${inventory}/transfer/`, { owner }),
  // keepLink: the old link works again once the new owner makes the page public.
  takeOver: (inventory: string, keepLink: boolean) => postData<SalesSettings>(`${base}inventories/${inventory}/take-over/`, { keep_link: keepLink }),
  publicPage: (token: string) => fetchData<PublicSales>(`${base}public/${encodeURIComponent(token)}/`),
  // offer: its id on the public page, if its photos were opened.
  countView: (token: string, offer?: string) => postData<void>(`${base}public/${encodeURIComponent(token)}/views/`, { offer }),
  askToBuy: (token: string, request: NewPurchaseRequest) => postData<{ token: string }>(`${base}public/${encodeURIComponent(token)}/requests/`, request),
  requestStatus: (token: string) => fetchData<PurchaseRequestStatus>(`${base}public-requests/${encodeURIComponent(token)}/`),
  withdrawRequest: (token: string) => deleteData<void>(`${base}public-requests/${encodeURIComponent(token)}/`),
  requests: (inventory: string) => fetchData<PurchaseRequest[]>(`${base}inventories/${inventory}/requests/`),
  // The items that aren't named are declined.
  acceptRequest: (request: string, items: number[], answer: string) => postData<PurchaseRequest>(`${base}requests/${request}/accept/`, { items, answer }),
  declineRequest: (request: string, answer: string) => postData<PurchaseRequest>(`${base}requests/${request}/decline/`, { answer }),
  removeRequest: (request: string) => deleteData<void>(`${base}requests/${request}/`),
  // In all requests that wait for an answer.
  declineItem: (inventory: string, item: { entry: string } | { kit_id: number }) => postData<void>(`${base}inventories/${inventory}/requests/decline-item/`, item),
  offers: (inventory: string) => fetchData<ListedOffer[]>(`${base}inventories/${inventory}/offers/`),
  views: (inventory: string) => fetchData<ViewTotals>(`${base}inventories/${inventory}/views/`),
  deleteViews: (inventory: string) => deleteData<void>(`${base}inventories/${inventory}/views/`),
  sales: (inventory: string) => fetchData<Sale[]>(`${base}inventories/${inventory}/sales/`),
}

// In the address of the public page: show only one collection, and start a request with an offer.
export const COLLECTION_PARAM = "collection"
export const ASK_PARAM = "ask"

export function publicSalesPath(token: string, params: Record<string, string> = {}) {
  const query = new URLSearchParams(params).toString()
  return `/public/sales/${token}${query && `?${query}`}`
}

export function publicSalesUrl(token: string, collection?: string) {
  return window.location.origin + publicSalesPath(token, collection ? { [COLLECTION_PARAM]: collection } : {})
}

/** The address of a visitor's private link to their request. */
export function publicPurchaseUrl(token: string) {
  return `${window.location.origin}/public/sales/requests/${token}`
}

function errorPayload(error: unknown): { code?: unknown; params?: Record<string, unknown> } | null {
  return error instanceof ApiError && error.payload && typeof error.payload === "object" ? error.payload : null
}

/** The items an error names, by their place in the call, or an empty list. */
export function refusedItems(error: unknown) {
  const items = errorPayload(error)?.params?.items
  return Array.isArray(items) ? items as { index: number; available?: number }[] : []
}

export const isNotAvailable = (error: unknown) => errorPayload(error)?.code === "sales_request_not_available"

/** Texts about kits are below sales.kits, those about pieces of an article below sales. */
export type TextGroup = "sales" | "sales.kits"

/** The translated text for an error of the sales API, by its code; otherwise the given fallback. */
export function salesErrorMessage(error: unknown, t: TFunction, fallbackKey: string, group: TextGroup = "sales") {
  const payload = errorPayload(error)
  return typeof payload?.code === "string"
    ? t([`${group}.errors.${payload.code}`, `sales.errors.${payload.code}`], { ...payload.params, defaultValue: t(fallbackKey) })
    : t(fallbackKey)
}
