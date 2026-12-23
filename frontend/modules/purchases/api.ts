import type { TFunction } from "i18next"

import { ApiError, deleteData, downloadFile, fetchData, patchData, postData } from "@/utils/api/base"

export type MemberAccess = "none" | "see" | "record"

/** What the member may do in an inventory. The last three are only there for those who may know them. */
export type Access = {
  inventory: string
  set_up: boolean
  can_see: boolean
  can_record: boolean
  is_owner: boolean
  can_take_over: boolean
  can_name_owner: boolean
  currency?: string
  all_members?: MemberAccess
  members?: { uuid: string; name: string; access: MemberAccess }[]
}

/** Pieces that went back to the shop. */
export type PurchaseReturn = {
  id: number
  quantity: number
  // For all returned pieces, possibly with postage.
  refund: string
  returned_on: string | null
  stock_removed: number
  note: string
}

export type PurchaseLine = {
  id: number
  // Null if the article is deleted or in another inventory.
  entry: string | null
  entry_name: string
  moved: boolean
  entry_created: boolean
  quantity: number
  // How many pieces of the article there are now.
  stock: number | null
  // How many of them aren't lent out, reserved or held for a buyer. Only there for a single purchase.
  free?: number | null
  stock_added: number
  // For all pieces, as a decimal text. Null means unknown.
  amount: string | null
  // The amount with its part of postage and discount.
  share: string | null
  // What each piece cost that wasn't returned, after refunds.
  price_per_piece: string | null
  left: number
  returns: PurchaseReturn[]
}

export type Receipt = { uuid: string; link: string | null; created_at: string }

export type PurchaseFields = {
  shop: string
  purchased_on: string | null
  order_number: string
  currency: string
  postage: string
  discount: string
  note: string
}

export type Purchase = PurchaseFields & {
  uuid: string
  inventory: string
  // Null if a price is unknown or there are no lines.
  total: string | null
  lines: PurchaseLine[]
  receipts: Receipt[]
}

export type LineKind = "new" | "stock" | "document"

export type NewLine = { kind: LineKind; quantity: number; amount: string | null } & (
  | { entry: string }
  | { article: { name: string; parent: string | null; category: string | null } }
)

export type PurchasePage = { count: number; page: number; pages: number; purchases: Purchase[]; shops: string[]; years: number[] }
export type PurchaseFilters = { search: string; shop: string; year: string }

export type CardLine = PurchaseLine & Pick<Purchase, "shop" | "purchased_on" | "currency" | "total"> & { purchase: string }
export type EntryPurchases = Access & {
  name?: string
  quantity?: number
  // The date in the article's own field.
  article_date?: string | null
  date_differs?: boolean
  lines?: CardLine[]
}

/** The entries of an inventory, as far as the form needs them. */
export type EntryOption = { uuid: string; name: string; type: "area" | "shelf" | "box" | "article"; parent: string | null }

const base = "/api/purchases/"
const inventoryPath = (inventory: string) => `${base}inventories/${inventory}/`
const purchasePath = (purchase: string) => `${base}purchases/${purchase}/`

export const purchasesApi = {
  access: (inventory: string) => fetchData<Access>(inventoryPath(inventory)),
  setUp: (inventory: string, currency: string) => postData<Access>(inventoryPath(inventory), { currency }),
  changeSettings: (inventory: string, changes: { currency?: string; all_members?: MemberAccess; members?: { user: string; access: MemberAccess }[] }) =>
    patchData<Access>(inventoryPath(inventory), changes),
  transfer: (inventory: string, user: string) => postData<Access>(`${inventoryPath(inventory)}transfer/`, { user }),
  takeOver: (inventory: string) => postData<Access>(`${inventoryPath(inventory)}take-over/`),

  list: (inventory: string, filters: Partial<PurchaseFilters> = {}, page = 1) => {
    const parameters = new URLSearchParams({ page: String(page) })
    for (const [name, value] of Object.entries(filters)) if (value) parameters.set(name, value)
    return fetchData<PurchasePage>(`${inventoryPath(inventory)}purchases/?${parameters}`)
  },
  get: (purchase: string) => fetchData<Purchase>(purchasePath(purchase)),
  record: (inventory: string, purchase: PurchaseFields & { lines: NewLine[] }) =>
    postData<Purchase>(`${inventoryPath(inventory)}purchases/`, purchase),
  change: (purchase: string, changes: Partial<PurchaseFields> & { lines?: { id: number; amount: string | null }[] }) =>
    patchData<Purchase>(purchasePath(purchase), changes),
  undo: (purchase: string, removeStock: boolean) => deleteData<void>(purchasePath(purchase), { remove_stock: removeStock }),
  addLine: (purchase: string, line: NewLine) => postData<Purchase>(`${purchasePath(purchase)}lines/`, line),
  removeLine: (line: number, removeStock: boolean) => deleteData<Purchase>(`${base}lines/${line}/`, { remove_stock: removeStock }),
  returnPieces: (line: number, returned: { quantity: number; refund: string; returned_on: string | null; note: string; remove_stock: boolean }) =>
    postData<Purchase>(`${base}lines/${line}/returns/`, returned),
  deleteReturn: (returned: number) => deleteData<Purchase>(`${base}returns/${returned}/`),

  addReceipt: (purchase: string, receipt: File | string) => {
    if (typeof receipt === "string") return postData<Receipt>(`${purchasePath(purchase)}receipts/`, { link: receipt })
    const data = new FormData()
    data.append("file", receipt)
    return postData<Receipt>(`${purchasePath(purchase)}receipts/`, data)
  },
  downloadReceipt: (receipt: string) => downloadFile(`${base}receipts/${receipt}/`, "receipt"),
  deleteReceipt: (receipt: string) => deleteData<void>(`${base}receipts/${receipt}/`),

  entry: (entry: string) => fetchData<EntryPurchases>(`${base}entries/${entry}/`),

  // Of the inventory of the purchase, which isn't always the one selected in the sidebar.
  entries: (inventory: string) => fetchData<EntryOption[]>(`/api/entries/?inventory=${inventory}`),
  categories: (inventory: string) => fetchData<{ uuid: string; name: string }[]>(`/api/article-categories/?inventory=${inventory}`),
}

/** The translated text for an error of the purchases API, by its code; otherwise the given fallback. */
export function purchasesErrorMessage(error: unknown, t: TFunction, fallbackKey: string) {
  if (error instanceof ApiError && error.payload && typeof error.payload === "object") {
    const { code, params } = error.payload as { code?: unknown; params?: Record<string, unknown> }
    if (typeof code === "string") return t(`purchases.errors.${code}`, { ...params, defaultValue: t(fallbackKey) })
  }
  return t(fallbackKey)
}
