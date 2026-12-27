import { fetchData } from "./base"

export const HISTORY_KINDS = ["entry_created", "entry_updated", "entry_moved", "entry_quantity_changed", "entry_status_changed", "entry_deleted"] as const
export type HistoryKind = (typeof HISTORY_KINDS)[number]

/** null before or after: there was nothing, or it belongs to another inventory. */
export type HistoryChange = {
  field: string
  /** null for an attachment that has no name, or whose name isn't kept. Of a piece: its serial number, or its note without one. */
  label?: string | null
  /** Of an attachment: its AttachmentKind, and the type of its file or "link". */
  kind?: string
  type?: string
  /** How many further photos. */
  count?: number
  before: unknown
  after: unknown
}

export type HistoryAuthor = {
  at: string
  /** null if nobody is known, or if the account is deleted. */
  user: string | null
  /** Their picture, if they have one and the reader shares an inventory with them. */
  user_image: string | null
  user_deleted: boolean
  source: "app" | "api_key" | "ai_chat" | "mcp" | "import" | "other"
  source_name: string
}

export type HistoryRow = HistoryAuthor & {
  id: number
  entry: string
  entry_name: string
  entry_type: "area" | "shelf" | "box" | "article"
  kind: HistoryKind
  changes: HistoryChange[]
  /** How many other entries of the inventory changed in the same action. */
  together_with: number
}

export type InventoryHistoryRow = HistoryRow & { exists: boolean; parent: string | null }

type Page<Row> = { results: Row[]; more: boolean; is_recording: boolean }
export type EntryHistory = Page<HistoryRow> & { created: HistoryAuthor | null; last_change: HistoryAuthor | null }
export type InventoryHistory = Page<InventoryHistoryRow> & { people: { uuid: string; name: string }[] }

function path(base: string, query: Record<string, string | number | undefined>) {
  const params = new URLSearchParams()
  for (const [name, value] of Object.entries(query)) if (value) params.set(name, String(value))
  return params.size > 0 ? `${base}?${params.toString()}` : base
}

export const historyApi = {
  ofEntry: (entry: string, before?: number) => fetchData<EntryHistory>(path(`/api/entries/${entry}/history/`, { before })),
  ofInventory: (inventory: string, query: { kind?: string; user?: string; before?: number }) =>
    fetchData<InventoryHistory>(path(`/api/inventories/${inventory}/history/`, query)),
}
