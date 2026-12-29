import type { TFunction } from "i18next"

import { ApiError, deleteData, downloadFile, fetchData, patchData, postData, putData } from "@/utils/api/base"

export type MemberAccess = "none" | "see" | "record"

/** Commercial purchases also have net amounts and tax rates, are cancelled instead of deleted, and changes are recorded. */
export type PurchaseKind = "private" | "commercial"

/** What the member may do in an inventory. The last five are only there for those who may know them. */
export type Access = {
  inventory: string
  set_up: boolean
  can_see: boolean
  can_record: boolean
  is_owner: boolean
  can_take_over: boolean
  can_name_owner: boolean
  currency?: string
  kind?: PurchaseKind
  // Also in a private inventory that was commercial before.
  has_changes?: boolean
  all_members?: MemberAccess
  members?: { uuid: string; name: string; image: string | null; access: MemberAccess }[]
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

/** A recorded piece that was bought with a line. */
export type LinePiece = {
  id: number
  // Null if the piece is deleted or its article is in another inventory. The rest is what it was called before.
  piece: string | null
  serial_number: string
  note: string
  gone: boolean | null
  // The return it went back to the shop with.
  returned: number | null
  // Null if it is the one of the line.
  warranty_until: string | null
}

export type PieceName = { uuid: string; serial_number: string; note: string }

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
  // The last day, for all pieces of the line.
  warranty_until: string | null
  pieces: LinePiece[]
  returns: PurchaseReturn[]
  // Only in commercial inventories, for the whole line. Null means not stated.
  tax_rate?: string | null
  net_amount?: string | null
}

export type Receipt = { uuid: string; link: string | null; created_at: string; replaced: boolean }

/** Only in commercial inventories. Null means not stated, which isn't the same as 0. */
export type CommercialFields = {
  invoice_number: string
  invoice_date: string | null
  postage_tax_rate: string | null
  postage_net: string | null
  discount_tax_rate: string | null
  discount_net: string | null
}

export type PurchaseFields = {
  shop: string
  purchased_on: string | null
  order_number: string
  currency: string
  postage: string
  discount: string
  note: string
}

export type Purchase = PurchaseFields & Partial<CommercialFields> & {
  uuid: string
  inventory: string
  // Null if a price is unknown or there are no lines.
  total: string | null
  lines: PurchaseLine[]
  receipts: Receipt[]
  // A cancelled purchase counts nowhere and doesn't change any more.
  cancelled: { at: string; reason: string } | null
  // The recorded pieces that could go, by the article. Only there for a single purchase.
  pieces_in_stock?: Record<string, PieceName[]>
}

export type LineKind = "new" | "stock" | "document"

export type NewLinePiece = ({ piece: string } | { serial_number: string; note: string }) & { warranty_until: string | null }

export type NewLine = { kind: LineKind; quantity: number; amount: string | null; warranty_until: string | null; pieces: NewLinePiece[]; take_field: boolean; tax_rate?: string | null; net_amount?: string | null } & (
  | { entry: string }
  | { article: { name: string; parent: string | null; category: string | null } }
)

export type PurchasePage = { count: number; page: number; pages: number; purchases: Purchase[]; shops: string[]; years: number[] }
/** One value that somebody changed. All are texts, null means that there was nothing. */
export type ChangedValue = {
  part: "purchase" | "line" | "return" | "piece" | "receipt" | "settings"
  id: string
  // Of the article, for everything that belongs to a line.
  name: string
  field: string
  before: string | null
  after: string | null
}
export type PurchaseChange = {
  id: number
  // Null for a deleted purchase and for the inventory itself.
  purchase: string | null
  shop: string
  purchased_on: string | null
  action: string
  user: string
  created_at: string
  values: ChangedValue[]
}
export type ChangePage = { count: number; page: number; pages: number; changes: PurchaseChange[] }
export type PurchaseFilters = { search: string; shop: string; year: string }

export type DisposalReason = "given_away" | "broken" | "lost" | "stolen"

/** What can be changed later. */
export type DisposalFields = {
  reason: DisposalReason
  disposed_on: string
  recipient: string
  // For all pieces together, for example from the insurer.
  received: string
  received_currency: string
  note: string
}

/** Pieces that were given away, broke, got lost or were stolen, with the value they had then. */
export type Disposal = DisposalFields & {
  id: number
  // Null if the article is deleted or in another inventory.
  entry: string | null
  entry_name: string
  stock: number | null
  place: string[]
  quantity: number
  stock_removed: number
  purchase: Money[]
  notes: ValueNote[]
  replacement: Money | null
  pieces: Omit<PieceName, "uuid">[]
}
export type NewDisposal = DisposalFields & { entry: string; quantity: number; remove_stock: boolean; pieces: string[] }
export type DisposalPage = { count: number; page: number; pages: number; disposals: Disposal[] }

export type CardLine = Omit<PurchaseLine, "pieces"> & Pick<Purchase, "shop" | "purchased_on" | "currency" | "total"> & {
  purchase: string
  // Whether a later purchase has the same piece. That one counts then.
  pieces: (LinePiece & { bought_again: boolean })[]
}
/** A piece of an article, as the form needs it. purchased: it is in a purchase already. The last three say why it is gone, if that is known. */
export type ArticlePiece = PieceName & { gone: boolean; purchased: boolean; disposed: boolean; returned: boolean; sold: boolean }
export type EntryPurchases = Access & {
  name?: string
  quantity?: number
  // The date in the article's own field.
  article_date?: string | null
  date_differs?: boolean
  // The length of the warranty in the article's own field.
  article_warranty_months?: number | null
  warranty_differs?: boolean
  // The serial number in the article's own field, which the first piece takes over.
  field_serial_number?: string | null
  pieces?: ArticlePiece[]
  lines?: CardLine[]
  disposals?: Disposal[]
}

export type Money = { currency: string; amount: string }

/** What a total has to say about some of its articles. The texts are in purchases.value.notes. */
export type ValueNote = "without_price" | "at_least" | "estimated" | "without_shares" | "without_replacement"

/** The value of several articles. The sums are by currency, because nothing is converted. */
export type ValueTotals = {
  // Those in stock.
  articles: number
  purchase: Money[]
  replacement: Money[]
  // How many articles each note is about.
  notes: Record<ValueNote, number>
}

export type ArticleValue = {
  stock: number
  // Several currencies only if the pieces were bought in several. Empty if no price is known.
  purchase: Money[]
  basis: "" | "currencies" | "at_least" | "average" | "price" | "piece"
  // How many pieces count with their own price, and how many have none.
  own: number
  unknown: number
  prices: { currency: string; average: string; known: number; bought: number } | null
  notes: ValueNote[]
  replacement: { each: string; currency: string; amount: string } | null
}

// The last three are only there for members who may see purchases, article and has_contents only for articles.
export type EntryValue = Access & { total?: ValueTotals; article?: ArticleValue; has_contents?: boolean }
export type AreaValue = ValueTotals & { uuid: string; name: string }
export type InventoryValue = { total: ValueTotals; areas: AreaValue[]; elsewhere: ValueTotals }
export type NotedArticles = {
  count: number
  page: number
  pages: number
  entry_name: string | null
  // place: the names of everything the article is in, from the outside in.
  articles: { uuid: string; name: string; quantity: number; place: string[] }[]
}

/** The disposals are a table of their own. The PDF has both. */
export type ReportFile = "pdf" | "csv" | "disposals"
export type ReportOptions = {
  value: "purchase" | "replacement"
  // Empty for the whole inventory.
  area: string
  // Empty for all articles.
  lowest: string
  photos: boolean
  // The first and the last day of the disposals, or null to leave them out.
  period: [string, string] | null
  // Of the disposals.
  notes: boolean
  recipients: boolean
}

/** The entries of an inventory, as far as the form needs them. */
export type EntryOption = { uuid: string; name: string; type: "area" | "shelf" | "box" | "article"; parent: string | null }

const base = "/api/purchases/"
const inventoryPath = (inventory: string) => `${base}inventories/${inventory}/`
const purchasePath = (purchase: string) => `${base}purchases/${purchase}/`

export const purchasesApi = {
  access: (inventory: string) => fetchData<Access>(inventoryPath(inventory)),
  setUp: (inventory: string, currency: string) => postData<Access>(inventoryPath(inventory), { currency }),
  changeSettings: (inventory: string, changes: { currency?: string; kind?: PurchaseKind; all_members?: MemberAccess; members?: { user: string; access: MemberAccess }[] }) =>
    patchData<Access>(inventoryPath(inventory), changes),
  transfer: (inventory: string, user: string) => postData<Access>(`${inventoryPath(inventory)}transfer/`, { user }),
  takeOver: (inventory: string) => postData<Access>(`${inventoryPath(inventory)}take-over/`),

  list: (inventory: string, filters: Partial<PurchaseFilters> = {}, page = 1) => {
    const parameters = new URLSearchParams({ page: String(page) })
    for (const [name, value] of Object.entries(filters)) if (value) parameters.set(name, value)
    return fetchData<PurchasePage>(`${inventoryPath(inventory)}purchases/?${parameters}`)
  },
  get: (purchase: string) => fetchData<Purchase>(purchasePath(purchase)),
  record: (inventory: string, purchase: PurchaseFields & Partial<CommercialFields> & { lines: NewLine[] }) =>
    postData<Purchase>(`${inventoryPath(inventory)}purchases/`, purchase),
  change: (purchase: string, changes: Partial<PurchaseFields & CommercialFields> & { lines?: { id: number; amount: string | null; warranty_until: string | null; tax_rate?: string | null; net_amount?: string | null }[] }) =>
    patchData<Purchase>(purchasePath(purchase), changes),
  // pieces are the recorded ones that leave the stock.
  undo: (purchase: string, removeStock: boolean, pieces: string[]) =>
    deleteData<void>(purchasePath(purchase), { remove_stock: removeStock }, { body: { pieces } }),
  // The commercial counterpart of undo.
  cancel: (purchase: string, reason: string, removeStock: boolean, pieces: string[]) =>
    postData<Purchase>(`${purchasePath(purchase)}cancel/`, { reason, remove_stock: removeStock, pieces }),
  changes: (inventory: string, purchase?: string, page = 1) =>
    fetchData<ChangePage>(`${inventoryPath(inventory)}changes/?${new URLSearchParams({ page: String(page), ...(purchase ? { purchase } : {}) })}`),
  addLine: (purchase: string, line: NewLine) => postData<Purchase>(`${purchasePath(purchase)}lines/`, line),
  removeLine: (line: number, removeStock: boolean, pieces: string[]) =>
    deleteData<Purchase>(`${base}lines/${line}/`, { remove_stock: removeStock }, { body: { pieces } }),
  linkPieces: (line: number, pieces: NewLinePiece[]) => postData<Purchase>(`${base}lines/${line}/pieces/`, { pieces, take_field: true }),
  changeWarranty: (piece: number, until: string | null) => patchData<Purchase>(`${base}pieces/${piece}/`, { warranty_until: until }),
  unlinkPiece: (piece: number) => deleteData<Purchase>(`${base}pieces/${piece}/`),
  returnPieces: (line: number, returned: { quantity: number; refund: string; returned_on: string | null; note: string; remove_stock: boolean; pieces: string[] }) =>
    postData<Purchase>(`${base}lines/${line}/returns/`, returned),
  deleteReturn: (returned: number) => deleteData<Purchase>(`${base}returns/${returned}/`),

  addReceipt: (purchase: string, receipt: File | string) => {
    if (typeof receipt === "string") return postData<Receipt>(`${purchasePath(purchase)}receipts/`, { link: receipt })
    const data = new FormData()
    data.append("file", receipt)
    return postData<Receipt>(`${purchasePath(purchase)}receipts/`, data)
  },
  downloadReceipt: (receipt: string) => downloadFile(`${base}receipts/${receipt}/`, "receipt"),
  markReceipt: (receipt: string, replaced: boolean) => patchData<Receipt>(`${base}receipts/${receipt}/`, { replaced }),
  deleteReceipt: (receipt: string) => deleteData<void>(`${base}receipts/${receipt}/`),

  entry: (entry: string) => fetchData<EntryPurchases>(`${base}entries/${entry}/`),

  disposals: (inventory: string, reason: DisposalReason | "", page = 1) =>
    fetchData<DisposalPage>(`${inventoryPath(inventory)}disposals/?${new URLSearchParams({ page: String(page), ...(reason ? { reason } : {}) })}`),
  dispose: (inventory: string, disposal: NewDisposal) => postData<Disposal>(`${inventoryPath(inventory)}disposals/`, disposal),
  changeDisposal: (disposal: number, changes: DisposalFields) => patchData<Disposal>(`${base}disposals/${disposal}/`, changes),
  valueDisposal: (disposal: number) => postData<Disposal>(`${base}disposals/${disposal}/value/`),
  undoDisposal: (disposal: number) => deleteData<void>(`${base}disposals/${disposal}/`),

  value: (inventory: string) => fetchData<InventoryValue>(`${inventoryPath(inventory)}value/`),
  notedArticles: (inventory: string, note: string, entry: string | null, page = 1) => {
    const parameters = new URLSearchParams({ note, page: String(page), ...(entry ? { entry } : {}) })
    return fetchData<NotedArticles>(`${inventoryPath(inventory)}value/articles/?${parameters}`)
  },
  entryValue: (entry: string) => fetchData<EntryValue>(`${base}entries/${entry}/value/`),
  downloadReport: (inventory: string, file: ReportFile, language: string, { value, area, lowest, photos, period, notes, recipients }: ReportOptions) => {
    const parameters = new URLSearchParams({
      file, language, value, photos: String(photos), ...(area ? { area } : {}), ...(lowest ? { lowest } : {}),
      ...(period ? { disposed_from: period[0], disposed_to: period[1], notes: String(notes), recipients: String(recipients) } : {}),
    })
    return downloadFile(`${inventoryPath(inventory)}report/?${parameters}`, `report.${file === "pdf" ? "pdf" : "csv"}`)
  },
  // With the first and the last day, or null for everything.
  downloadPurchases: (inventory: string, file: "csv" | "zip", period: [string, string] | null, cancelled: boolean) => {
    const parameters = new URLSearchParams({ file, cancelled: String(cancelled), ...(period ? { first: period[0], last: period[1] } : {}) })
    return downloadFile(`${inventoryPath(inventory)}export/?${parameters}`, `purchases.${file}`)
  },
  // For one piece.
  setReplacementValue: (entry: string, value: Money) => putData<EntryValue>(`${base}entries/${entry}/replacement-value/`, value),
  removeReplacementValue: (entry: string) => deleteData<EntryValue>(`${base}entries/${entry}/replacement-value/`),

  // Of the inventory of the purchase, which isn't always the one selected in the sidebar.
  entries: (inventory: string) => fetchData<EntryOption[]>(`/api/entries/?inventory=${inventory}`),
  categories: (inventory: string) => fetchData<{ uuid: string; name: string }[]>(`/api/article-categories/?inventory=${inventory}`),
}

/** Whether the purchase comes from a commercial inventory: only then the answer has these fields. */
export const isCommercial = (purchase: Purchase) => purchase.invoice_number !== undefined

/** The translated text for an error of the purchases API, by its code; otherwise the given fallback. */
export function purchasesErrorMessage(error: unknown, t: TFunction, fallbackKey: string) {
  if (error instanceof ApiError && error.payload && typeof error.payload === "object") {
    const { code, params } = error.payload as { code?: unknown; params?: Record<string, unknown> }
    if (typeof code === "string") {
      const own = t(`purchases.errors.${code}`, { ...params, defaultValue: "" })
      const text = own || t(`articles.pieces.errors.${code}`, { defaultValue: t(fallbackKey) })
      return code === "purchases_article_unavailable" || typeof params?.line !== "number"
        ? text : t("purchases.errors.inLine", { line: params.line, error: text })
    }
  }
  return t(fallbackKey)
}
