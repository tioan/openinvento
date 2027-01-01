import { todayIn } from "../days"
import { deleteData, downloadFile, fetchData, patchData, postData } from "./base"
import type { SheetOptions } from "./label-batches"

// type defintions

export type Inventory = {
  uuid: string
  name: string
  identifier: string
  label_code_grouping: LabelCodeGrouping
  // In which whole days are counted, e.g. "Europe/Berlin". Empty: in that of each member's browser.
  time_zone: string
  updated_at: string
  oidc_managed: boolean // members come from single sign-on groups
  // Of the user, see hooks/use-can.ts. Only where the server lists the inventories of the user.
  role?: InventoryRole
  actions?: InventoryAction[]
}

export const INVENTORY_ROLES = ["viewer", "borrower", "editor", "admin"] as const
export type InventoryRole = (typeof INVENTORY_ROLES)[number]

/** What a role allows. The server decides, also by the switches of the inventory (backend/account_auth/roles.py). */
export type InventoryAction =
  | "read" | "borrow" | "edit" | "admin"
  | "delete" | "take_stock" | "history" | "inventory_history" | "publish"

// How label codes are printed for people to read; scans always contain the code without separators.
export type LabelCodeGrouping = "4-4" | "2-2-2-2" | "none"

export type ThirdPartyProviderType = string

export type ThirdPartyProviderConfiguration = {
  provider: string
  type: ThirdPartyProviderType
  display_name: string
  type_label: string
  requires_api_key: boolean
  requires_model?: boolean
  default_model?: string
}

export type ThirdPartyProvider = {
  uuid: string
  inventory: string
  provider: string
  type: ThirdPartyProviderType
  name: string
  model_name: string
  has_api_key: boolean
  created_at: string
  updated_at: string
}

export type MCPSettingsData = { enabled: boolean }
export type MCPToken = { id: number; name: string; prefix: string; created_at?: string; last_used_at?: string | null; token?: string }

export type BarcodeProduct = {
  barcode: string
  name: string
  brand: string
  description: string
  image: string | null
  source: string
}

export type InventoryEntry = EntityBase & {
  type: "area" | "shelf" | "box" | "article"
  parent: string | null // parent entry uuid
  // The fixed code on printed labels, or null until the entry is first printed with it.
  label_code?: string | null
  // Whether the label was printed in advance, so that it can be detached again.
  label_from_batch?: boolean
  image: string | null
  description?: string | null
  quantity?: number
  stock_tracking?: boolean
  // Set by the server: an article with stock tracking at or below its minimum quantity.
  low_stock?: boolean
  icon?: string | null
  category?: string | null
  tags?: Tag[]
  tag_details?: Tag[]
  field_values?: ArticleFieldValue[]
  category_fields?: CategoryField[]
  barcodes?: Barcode[]
}

export type BarcodeKind = "ean" | "isbn" | "pzn" | "other"
export type Tag = EntityBase & { color: string }
// Product barcodes of an entry. Saving sends the whole list as barcodes_input; an empty kind is detected by the backend.
export type Barcode = { kind: BarcodeKind; value: string }

// area is the area around it, null at the top level.
export type Area = InventoryEntry & { type: "area"; area: string | null }
export type Shelf = InventoryEntry & { type: "shelf"; area: string }
export type Box = InventoryEntry & { type: "box"; area: string; shelf: string | null; parent_box: string | null }
export type Article = InventoryEntry & {
  type: "article"
  area: string | null
  shelf: string | null
  box: string | null
  description: string | null
  quantity: number
  stock_tracking: boolean
  icon: string | null
  category: string | null
  field_values: ArticleFieldValue[]
  category_fields: CategoryField[]
}

// One item of an article with its own serial number. Gone pieces are kept and have the time they left.
export type Piece = {
  uuid: string
  entry: string
  serial_number: string
  note: string
  gone_at: string | null
  created_at: string
  // Other entries of the inventory with the same serial number.
  other_entries: Pick<InventoryEntry, "uuid" | "name" | "type">[]
}
export type NewPiece = Pick<Piece, "serial_number" | "note">
// Every change of a piece answers with this, because most of them also change the stock.
export type PiecesState = {
  quantity: number
  // The value of the category field that the first pieces take over.
  field_serial_number: string | null
  pieces: Piece[]
}
// A serial number that a search or a scan has found. Without a piece, it's the one in the category field.
export type SerialNumberMatch = { serial_number: string; piece: string | null; gone: boolean }

export type MagicArticleDraft = Pick<Article, "name" | "description" | "quantity" | "icon" | "area" | "shelf" | "box" | "category" | "stock_tracking">

// serial_numbers has those that match the search. columns has the values that were asked for with the parameter columns.
export type SearchResult = InventoryEntry & { serial_numbers: SerialNumberMatch[]; columns?: Record<string, unknown> }
// A manufacturer, category or tag, and how many entries are left with it. The key "" stands for entries without one.
export type SearchChoice = { key: string; name: string; count: number }
export type SearchPageResult = {
  count: number
  results: SearchResult[]
  filters: Record<"manufacturer" | "category" | "tag" | "type", SearchChoice[]>
}
// A field to filter by. Without categories, all entries have it.
export type SearchField = Pick<CategoryField, "key" | "label" | "options"> & { field_type: string; categories: string[] }
export type SearchFilters = {
  areas: { uuid: string; name: string; inventory: string; parent: string | null }[]
  fields: SearchField[]
  // All fields, as columns of the table.
  columns: Pick<CategoryField, "key" | "label">[]
  modules: { name: string; choices: { value: string; name: string }[] }[]
}

/** What new entries of a type can start with. */
export type EntryTemplate = {
  uuid: string
  inventory: string
  name: string
  type: InventoryEntry["type"]
  // The suggested name of the entry. Empty if there is none.
  entry_name: string
  description: string
  quantity: number
  stock_tracking: boolean
  icon: string
  category: string | null
  image: string | null
  image_small: string | null
  tag_details: Tag[]
  field_values: Pick<ArticleFieldValue, "field" | "key" | "value">[]
}

/** A search that was stored under a name. */
export type SavedFilter = {
  uuid: string
  inventory: string
  name: string
  // The parameters of the address of the search page.
  query: string
  // Whether all members of the inventory see it.
  is_shared: boolean
  is_own: boolean
  owner_name: string
  // The person who created it has left the inventory, so any member may delete it.
  is_orphaned: boolean
}

export const ATTACHMENT_KINDS = ["manual", "receipt", "warranty", "photo", "other"] as const
export type AttachmentKind = (typeof ATTACHMENT_KINDS)[number]

export type ArticleAttachment = {
  id: number
  // Empty if nobody has given it one.
  name: string
  kind: AttachmentKind
  // The address of a link. Empty for a file.
  link: string
  extension: string
  url: string
  size: number | null
  is_image: boolean
  created_at: string
}

/** A further photo of an entry. The first one is the image of the entry. */
export type EntryPhoto = {
  uuid: string
  image: string
  image_small: string
  position: number
  // Whether pages that open without signing in may show it.
  is_public: boolean
}

export type ArticleFieldValue = {
  field: string
  key: string
  value: string | number | boolean | null
  notify_on_date: boolean
}

export type CategoryField = EntityBase & {
  key: string
  label: string
  field_type: string
  options: string[]
  category: string | null
}

export type ArticleCategory = EntityBase & {
  fields: CategoryField[]
  category_fields?: CategoryField[]
  // Put in front of the identifiers of new entries in this category; empty for none.
  prefix?: string
  // New articles in this category start with this icon; empty for none.
  icon?: string
}

export type DashboardData = {
  counts: { areas: number; articles: number; categories: number; added_last_7_days: number }
  category_counts: Array<{ name: string | null; count: number }>
  last_added: Array<{ uuid: string; name: string; type: "area" | "shelf" | "box" | "article"; parent: string | null; created_at: string }>
}

export type CodePdfOptions = {
  uuids: string[]
  code_type: "qr" | "barcode"
  size: "a4" | "a5" | "letter"
  layout: "horizontal" | "vertical"
  error_correction: "M" | "L"
  // What the codes contain, per print job: the fixed label code (created on first print) or the identifier.
  content: "label_code" | "identifier"
  // Overrides the inventory's default grouping of printed label codes for this print job.
  grouping?: LabelCodeGrouping
  // Print the entry's name above the code, shortened to fit. Always sent, so the server's default never decides.
  name: boolean
  // A sticker sheet, roll or own format instead of the grid. size, layout and error_correction don't count then.
  sheet?: SheetOptions
}

// The printed contents of a box, shelf or area.
export type DuplicateContents = "none" | "containers" | "all"

export type DuplicateOptions = {
  // Of a single copy. Several count on from it.
  name: string
  count: number
  contents: DuplicateContents
  // Whether the copies get the further photos too.
  photos: boolean
}

export type EntryCopy = { uuid: string; name: string }

export type DuplicatePreview = {
  names: string[]
  // How many entries it creates with everything in them, and how many are allowed.
  entries: number
  max_entries: number
  contents: Record<Exclude<DuplicateContents, "none">, number>
  // The further photos of everything that is copied.
  photos: number
}

export type ContentsPdfOptions = {
  size: "a4" | "a5" | "letter"
  first_level_only: boolean
  // The main photo of each entry.
  images: boolean
  // The language of the PDF's fixed texts.
  lang: string
}

// An entry whose name the label font can't draw, with the characters it lacks. A sheet leaves such a name out.
export type UnprintableName = { uuid: string; name: string; characters: string }

// Labels for label printers as PNG in printer dots; several entries come back as a ZIP of PNGs.
export type LabelLayout = "large" | "compact" | "narrow" | "beside"
// A tape the server can render labels for, with the layouts that fit on it (the first is the default).
// length_mm is set for labels with a fixed size, and null for tape.
export type LabelMedia = { id: string; system: string; width_mm: number; length_mm: number | null; dpi: number; name?: string; layouts: LabelLayout[] }
export type LabelOptions = { default_media: string; max_labels: number; media: LabelMedia[] }
export type CodeLabelOptions = {
  uuids: string[]
  media: string
  layout: LabelLayout
  // Print the entry's name after the code and identifier.
  name: boolean
  // What the QR code and the printed code contain, like CodePdfOptions.
  content: CodePdfOptions["content"]
  grouping?: LabelCodeGrouping
  // Print the names of what is in a box, shelf or area after that, as many as fit. Not for articles.
  contents?: boolean
  // Render without creating a label code: an entry without one gets a sample code that isn't stored.
  preview?: boolean
}

// The QR code of the printed labels as an SVG document, and the label code for people to read.
export type EntryQrCode = { svg: string; code: string }

// Whether printed QR codes hold a URL, and the origin it points at (empty without a URL).
export type QrCodeSettings = { include_url: boolean; base_url: string }

export type CodeLookupMatch = {
  uuid: string
  identifier: string
  name: string
  type: "article" | "area" | "shelf" | "box" | "category" | "field"
  inventory: { uuid: string; name: string }
  matched_by: "label_code" | "identifier" | "barcode" | "serial_number"
  // Only for a match by serial number.
  serial_number?: SerialNumberMatch
}

// An identifier matches one entry, a barcode or serial number can match several. No match is a 404.
export type CodeLookupResult = { matches: CodeLookupMatch[] }

/** What depends on a member, for the question before their role is lowered. */
export type MemberThing = { kind: string; count: number; needs_edit: boolean }

/** Where its text can be: external modules bring their own, and have their name in the kind. */
export const memberThingKeys = (kind: string) => [`roles.things.${kind}`, `modules.${kind}`]

export type InventoryUser = {
  uuid: string
  username: string
  email?: string
  name: string
  is_superuser: boolean
  require_reset: boolean
  image: string | null
  // Only in member lists: false for members the single sign-on group sync manages.
  removable?: boolean
  role?: InventoryRole
  // The role comes from a single sign-on group, so nobody can change it here.
  role_from_group?: boolean
  // Only for Admins.
  things?: MemberThing[]
}

/** The switches of an inventory for its roles, and what is public there without belonging to an Admin. */
export type RoleSettings = {
  editors_delete: boolean
  borrowers_take_stock: boolean
  everybody_sees_history: boolean
  only_admins_publish: boolean
  new_member_role: InventoryRole
  public_count: number
  public: { kind: string; name: string; path: string; owner: string | null }[]
}

export type InventoryWithoutAdmin = {
  uuid: string
  name: string
  members: { uuid: string; username: string; name: string; role: InventoryRole; role_from_group: boolean }[]
}

export type InventoryMembership = {
  inventory: Inventory // inventory uuid
  members: InventoryUser[]
  available_users: InventoryUser[]
  can_invite: boolean
  new_member_role: InventoryRole
}

export type ImportInventoryResult = { created: number; area: number; article: number }
export type InventoryImportPayload = { source: string; credentials: Record<string, string> }

type EntityBase = {
  uuid: string
  identifier: string
  // The fixed code on printed labels; null until the entry is first printed with it.
  label_code?: string | null
  inventory: string
  name: string
  created_at: string
  updated_at: string
}

type EntityPath = "areas" | "shelves" | "boxes" | "articles" | "entries" | "article-categories" | "category-fields" // for API endpoints that don't have a specific type mapping
type CreatePayload = Record<string, unknown> | FormData
type EntryRecord = InventoryEntry
type EntryQuery = {
  type?: EntryRecord["type"]
  within?: string
  ids?: string[]
  includeAncestors?: boolean
  root?: boolean
}

const SELECTED_INVENTORY_KEY = "selectedInventoryUuid" // key for localStorage to store the selected inventory UUID
const INVENTORIES_CHANGED_EVENT = "openinvento:inventories-changed"

let availableInventories: Inventory[] = []
let inventoryState = {
  inventories: availableInventories,
  selectedInventory: null as Inventory | null,
  selectedInventoryUuid: null as string | null,
}

const entryPath = "/api/entries/"
const entryTypeForPath: Record<string, EntryRecord["type"]> = {
  areas: "area",
  shelves: "shelf",
  boxes: "box",
  articles: "article",
}


// functions

export function getSelectedInventory(inventories: Inventory[] = availableInventories) {
  const storedUuid = localStorage.getItem(SELECTED_INVENTORY_KEY)
  const selected = inventories.find((inventory) => inventory.uuid === storedUuid)
  const fallback = selected ?? inventories[0] ?? null
  if (fallback && fallback.uuid !== storedUuid) {
    localStorage.setItem(SELECTED_INVENTORY_KEY, fallback.uuid)
  }
  return fallback
}

export function setAvailableInventories(inventories: Inventory[]) {
  availableInventories = inventories
  updateInventoryState()
  window.dispatchEvent(new Event(INVENTORIES_CHANGED_EVENT))
}

export function getAvailableInventories() {
  return availableInventories
}

/** Today where the inventory counts its days, by default the selected one. */
export function inventoryToday(inventory: string | null = getSelectedInventoryUuid()) {
  return todayIn(availableInventories.find(({ uuid }) => uuid === inventory)?.time_zone)
}

/** Another tab can choose an inventory that was created after this one loaded the list. */
export function isSelectedInventoryUnknown() {
  const storedUuid = getSelectedInventoryUuid()
  return storedUuid !== null && !availableInventories.some(({ uuid }) => uuid === storedUuid)
}

export function subscribeToInventoryChanges(listener: () => void) {
  const sync = (event: Event) => {
    // Falling back to a known inventory would undo that choice in all tabs. The sidebar loads the list again.
    if (event.type === "storage" && isSelectedInventoryUnknown()) return
    updateInventoryState()
    listener()
  }
  window.addEventListener(INVENTORIES_CHANGED_EVENT, sync)
  window.addEventListener("storage", sync)
  return () => {
    window.removeEventListener(INVENTORIES_CHANGED_EVENT, sync)
    window.removeEventListener("storage", sync)
  }
}

export function setSelectedInventory(uuid: string) {
  localStorage.setItem(SELECTED_INVENTORY_KEY, uuid)
  updateInventoryState()
  window.dispatchEvent(new Event(INVENTORIES_CHANGED_EVENT))
}

export function getSelectedInventoryUuid() {
  return localStorage.getItem(SELECTED_INVENTORY_KEY)
}

export function getInventoryState() {
  return inventoryState
}

function updateInventoryState() {
  const selectedInventory = getSelectedInventory()
  inventoryState = {
    inventories: availableInventories,
    selectedInventory,
    selectedInventoryUuid: selectedInventory?.uuid ?? null,
  }
}

export function clearSelectedInventory() {
  localStorage.removeItem(SELECTED_INVENTORY_KEY)
  updateInventoryState()
  window.dispatchEvent(new Event(INVENTORIES_CHANGED_EVENT))
}

function scopedPath(path: string) {
  const uuid = localStorage.getItem(SELECTED_INVENTORY_KEY)
  return uuid ? `${path}?inventory=${encodeURIComponent(uuid)}` : path
}

function toEntryPayload(kind: string, payload: CreatePayload) {
  const type = entryTypeForPath[kind]
  if (!type) return payload

  if (payload instanceof FormData) {
    const data = new FormData()
    payload.forEach((value, key) => {
      const isLocationField = ["area", "shelf", "box", "parent_box", "field_values"].includes(key)
      if (!isLocationField && key !== "tags") data.append(key, value)
    })

    const parent = getParentValue(type, payload)
    data.append("type", type)
    // An article may have no location, so an empty parent has to reach the backend to clear it.
    // The parent of an area is given as such, so it is already copied, also an empty one.
    if (type !== "area" && parent !== null && (parent !== "" || type === "article")) data.append("parent", String(parent))

    const fieldValues = payload.get("field_values")
    if (fieldValues !== null) data.append("field_values_input", fieldValues)
    const tags = payload.get("tags")
    if (tags !== null) data.append("tags", tags)
    return data
  }

  const data = { ...payload }
  const parent = getParentValue(type, data)
  for (const key of ["area", "shelf", "box", "parent_box"]) delete data[key]
  if ("field_values" in data) {
    data.field_values_input = data.field_values
    delete data.field_values
  }
  if (Array.isArray(data.tags)) {
    data.tags = data.tags.map((tag) =>
      typeof tag === "string" ? tag : (tag as Tag).uuid,
    )
  }
  return { ...data, type, ...(parent !== undefined ? { parent } : {}) }
}

function getParentValue(type: EntryRecord["type"], payload: FormData | Record<string, unknown>) {
  // Helper function to get the parent value of a key from either FormData or a plain object
  const getValue = (key: string) => payload instanceof FormData ? payload.get(key) : payload[key]

  if (type === "shelf") return getValue("area")
  if (type === "box") return getValue("parent_box") || getValue("shelf") || getValue("area")
  if (type === "article") return getValue("box") || getValue("shelf") || getValue("area")
  // An area has its parent as such. Without one in the payload it keeps the parent it has.
  return getValue("parent")
}

// API functions -> added params for backend requests
function entriesPath(query: EntryQuery = {}) {
  const params = new URLSearchParams()
  const inventory = localStorage.getItem(SELECTED_INVENTORY_KEY)
  if (inventory) params.set("inventory", inventory)
  if (query.type) params.set("type", query.type)
  if (query.within) params.set("within", query.within)
  if (query.ids?.length) params.set("ids", query.ids.join(","))
  if (query.includeAncestors) params.set("include_ancestors", "true")
  if (query.root) params.set("root", "true")
  return `${entryPath}?${params.toString()}`
}

function mapEntryLocations(all: EntryRecord[]) {
  const byId = new Map(all.map((entry) => [entry.uuid, entry]))
  const legacy = (entry: EntryRecord) => {
    let node = entry.parent ? byId.get(entry.parent) : undefined
    const ancestry: EntryRecord[] = []
    const visited = new Set<string>()
    while (node && !visited.has(node.uuid)) {
      ancestry.push(node); visited.add(node.uuid)
      node = node.parent ? byId.get(node.parent) : undefined
    }
    const area = ancestry.find((item) => item.type === "area")?.uuid ?? (entry.type === "shelf" ? entry.parent : null)
    const shelf = ancestry.find((item) => item.type === "shelf")?.uuid ?? null
    const box = ancestry.find((item) => item.type === "box")?.uuid ?? null
  return {
    ...entry,
    tags: entry.tag_details ?? [],
    area,
    shelf,
    box,
    parent_box: entry.type === "box" && ancestry[0]?.type === "box"
      ? ancestry[0].uuid
      : null,
  }
  }
  return all.map(legacy)
}

async function listEntries(query: EntryQuery = {}) {
  const entries = await fetchData<EntryRecord[]>(entriesPath(query))
  return mapEntryLocations(entries)
}

async function listEntryType<T>(type: EntryRecord["type"], query: Omit<EntryQuery, "type"> = {}): Promise<T[]> {
  const needsAncestors = type === "box" || type === "article"
  const entries = await listEntries({ ...query, type, includeAncestors: needsAncestors })
  return entries.filter((entry) => entry.type === type) as T[]
}

async function getEntry<T>(uuid: string): Promise<T | null> {
  const entries = await listEntries({ ids: [uuid], includeAncestors: true })
  return (entries.find((entry) => entry.uuid === uuid) as T | undefined) ?? null
}

function entryEndpoint(kind: string) { return entryTypeForPath[kind] ? entryPath : `/api/${kind}/` }

export const inventoryApi = {
  createInventory: (name: string, timeZone: string) => postData<Inventory>("/api/inventories/", { name, time_zone: timeZone }),
  addPieces: (entry: string, payload: { pieces: NewPiece[]; raise_stock?: boolean; take_field?: boolean }) =>
    postData<PiecesState>(`/api/entries/${entry}/pieces/`, payload),
  addMember: (inventory: string, userUuid: string, role: InventoryRole) =>
    postData<InventoryUser>(`/api/inventories/${inventory}/members/`, { user_uuid: userUuid, role }),
  changeMemberRole: (inventory: string, userUuid: string, role: InventoryRole) =>
    patchData<InventoryUser>(`/api/inventories/${inventory}/members/${userUuid}/`, { role }),
  getRoleSettings: (inventory: string) => fetchData<RoleSettings>(`/api/inventories/${inventory}/role-settings/`),
  updateRoleSettings: (inventory: string, changes: Partial<Omit<RoleSettings, "public" | "public_count">>) =>
    patchData<RoleSettings>(`/api/inventories/${inventory}/role-settings/`, changes),
  // For instance administrators.
  listInventoriesWithoutAdmin: () => fetchData<{ inventories: InventoryWithoutAdmin[] }>("/api/inventories-without-admin/"),
  nameAdmin: (inventory: string, userUuid: string) =>
    postData<InventoryWithoutAdmin>(`/api/inventories-without-admin/${inventory}/`, { user: userUuid }),
  create: async <T>(kind: EntityPath, payload: CreatePayload) => {
    const result = await postData<EntryRecord>(entryEndpoint(kind), toEntryPayload(kind, payload))
    return entryTypeForPath[kind] ? (await getEntry<T>(result.uuid) ?? result as T) : result as T
  },
  listTemplates: (inventory: string, type?: InventoryEntry["type"]) =>
    fetchData<EntryTemplate[]>(`/api/entry-templates/?${new URLSearchParams({ inventory, ...(type && { type }) })}`),
  // Forms, because they can have a photo. tags and field_values_input are JSON and replace what is stored.
  createTemplate: (payload: FormData) => postData<EntryTemplate>("/api/entry-templates/", payload),
  updateTemplate: (uuid: string, payload: FormData) => patchData<EntryTemplate>(`/api/entry-templates/${uuid}/`, payload),
  deleteTemplate: (uuid: string) => deleteData<void>(`/api/entry-templates/${uuid}/`),
  saveAsTemplate: (entry: string, name: string) =>
    postData<EntryTemplate>("/api/entry-templates/", { from_entry: entry, name }),
  duplicateEntry: (uuid: string, options: DuplicateOptions) =>
    postData<{ uuid: string; copies: EntryCopy[] }>(`/api/entries/${uuid}/duplicate/`, options),
  // Asks what the copies would be, and creates nothing.
  checkDuplicate: (uuid: string, options: DuplicateOptions) =>
    postData<DuplicatePreview>(`/api/entries/${uuid}/duplicate/`, { ...options, check_only: true }),
  createThirdPartyProvider: (payload: {
    inventory: string
    provider: string
    type: ThirdPartyProviderType
    name: string
    api_key?: string
    model_name?: string
  }) => postData<ThirdPartyProvider>("/api/third-party-providers/", payload),
  getMCPSettings: (inventory: string) => fetchData<MCPSettingsData>(`/api/mcp/inventories/${inventory}/settings/`),
  updateMCPSettings: (inventory: string, changes: Partial<MCPSettingsData>) => patchData<MCPSettingsData>(`/api/mcp/inventories/${inventory}/settings/`, changes),
  getMCPTokens: (inventory: string) => fetchData<MCPToken[]>(`/api/mcp/inventories/${inventory}/tokens/`),
  createMCPToken: (inventory: string, name: string) => postData<MCPToken>(`/api/mcp/inventories/${inventory}/tokens/`, { name }),
  deleteMCPToken: (inventory: string, token: number) => deleteData<void>(`/api/mcp/inventories/${inventory}/tokens/${token}/`),
  deleteInventory: (inventory: string, queryParams?: Record<string, unknown>) =>
    deleteData<void>(`/api/inventories/${inventory}/`, queryParams),
  deletePiece: (uuid: string) => deleteData<void>(`/api/pieces/${uuid}/`),
  deleteThirdPartyProvider: (uuid: string) =>
    deleteData<void>(`/api/third-party-providers/${uuid}/`),
  exportInventoryCsv: (inventory: string, historyNames: boolean) =>
    downloadFile(`/api/inventories/${inventory}/export/?history_names=${historyNames}`, `inventory-${inventory}-csv-export.zip`),
  getInventoryImportSources: (inventory: string) =>
    fetchData<{ sources: string[] }>(`/api/inventories/${inventory}/import/`),
  importInventory: (inventory: string, payload: InventoryImportPayload) =>
    postData<ImportInventoryResult>(`/api/inventories/${inventory}/import/`, payload),
  generateCodesPdf: (options: CodePdfOptions) =>
    postData<Blob>("/api/codes/pdf/", options),
  // Creates the container's label code if it has none yet.
  generateContentsPdf: (uuid: string, options: ContentsPdfOptions) =>
    postData<Blob>(`/api/entries/${uuid}/contents-pdf/`, options),
  // Asks which names a sheet would leave out. Creates no label codes and no PDF.
  checkCodeNames: (options: CodePdfOptions) =>
    postData<{ unprintable: UnprintableName[] }>("/api/codes/pdf/", { ...options, check_only: true }),
  generateLabelPrinterLabels: (options: CodeLabelOptions) =>
    postData<Blob>("/api/codes/label-printer/", options),
  // One label with the error correction it got, which depends on the tape and the code's content.
  getLabelPrinterOptions: () => fetchData<LabelOptions>("/api/codes/label-printer/options/"),
  generateLabelPrinterPreview: async (options: Omit<CodeLabelOptions, "uuids"> & { uuid: string }) => {
    let errorCorrection = ""
    const { uuid, ...rest } = options
    const image = await postData<Blob>("/api/codes/label-printer/", { ...rest, uuids: [uuid] }, {
      onResponse: (response) => { errorCorrection = response.headers.get("X-Label-Error-Correction") ?? "" },
    })
    return { image, errorCorrection }
  },
  // Creates the label code if the entry has none yet, like printing does.
  getQrCode: (uuid: string) => postData<EntryQrCode>("/api/codes/qr/", { uuid }),
  getQrCodeSettings: () => fetchData<QrCodeSettings>("/api/codes/qr-settings/"),
  getDashboard: () => fetchData<DashboardData>(scopedPath("/api/dashboard/")),
  getEntry: <T>(uuid: string) => getEntry<T>(uuid),
  /** An entry of any inventory with the names of the places it is in, the outermost first. */
  getEntryWithPlaces: async ({ uuid, inventory }: Pick<CodeLookupMatch, "uuid" | "inventory">) => {
    const query = new URLSearchParams({ inventory: inventory.uuid, ids: uuid, include_ancestors: "true" })
    const found = new Map((await fetchData<EntryRecord[]>(`${entryPath}?${query}`)).map((entry) => [entry.uuid, entry]))
    const entry = found.get(uuid)
    if (!entry) return null
    const places: string[] = []
    for (let place = found.get(entry.parent ?? ""); place; place = found.get(place.parent ?? "")) places.unshift(place.name)
    return { entry: entry as InventoryEntry, places }
  },
  getMembership: (inventory: string) =>
    fetchData<InventoryMembership>(`/api/inventories/${inventory}/members/`),
  getPieces: (entry: string) => fetchData<PiecesState>(`/api/entries/${entry}/pieces/`),
  listArticleAttachments: (entry: string) =>
    fetchData<ArticleAttachment[]>(`/api/article-attachments/?entry=${encodeURIComponent(entry)}`),
  listEntryPhotos: (entry: string) => fetchData<EntryPhoto[]>(`/api/entries/${entry}/photos/`),
  uploadEntryPhoto: (entry: string, file: File) => {
    const payload = new FormData()
    // Not the name of the file, which nobody needs.
    payload.append("image", file, "photo.jpg")
    return postData<EntryPhoto>(`/api/entries/${entry}/photos/`, payload)
  },
  // For all further photos of the entry at once. The order names every photo.
  changeEntryPhotos: (entry: string, changes: { order?: string[]; is_public?: boolean }) =>
    patchData<EntryPhoto[]>(`/api/entries/${entry}/photos/`, changes),
  changeEntryPhoto: (entry: string, photo: string, changes: { is_public: boolean }) =>
    patchData<EntryPhoto>(`/api/entries/${entry}/photos/${photo}/`, changes),
  // The former main photo becomes a further one that isn't public.
  makeMainPhoto: (entry: string, photo: string) =>
    postData<{ image: string; photos: EntryPhoto[] }>(`/api/entries/${entry}/photos/${photo}/main/`, {}),
  removeMainPhoto: (entry: string) => patchData<InventoryEntry>(`/api/entries/${entry}/`, { image: null }),
  removeEntryPhoto: (entry: string, photo: string) => deleteData<void>(`/api/entries/${entry}/photos/${photo}/`),
  listArticles: (query?: Omit<EntryQuery, "type">) =>
    listEntryType<Article>("article", query),
  listAreas: (query?: Omit<EntryQuery, "type">) =>
    listEntryType<Area>("area", query),
  listBoxes: (query?: Omit<EntryQuery, "type">) =>
    listEntryType<Box>("box", query),
  listCategories: () =>
    fetchData<ArticleCategory[]>(scopedPath("/api/article-categories/")),
  listCategoryFields: () =>
    fetchData<CategoryField[]>(scopedPath("/api/category-fields/")),
  listEntries,
  listInventories: () => fetchData<Inventory[]>("/api/inventories/"),
  listShelves: (query?: Omit<EntryQuery, "type">) =>
    listEntryType<Shelf>("shelf", query),
  listThirdPartyProviderConfigurations: () =>
    fetchData<ThirdPartyProviderConfiguration[]>("/api/third-party-providers/configurations/"),
  listTags: () => fetchData<Tag[]>(scopedPath("/api/tags/")),
  createTag: (payload: { inventory: string; name: string; color: string }) => postData<Tag>("/api/tags/", payload),
  updateTag: (uuid: string, payload: { name?: string; color?: string }) => patchData<Tag>(`/api/tags/${uuid}/`, payload),
  deleteTag: (uuid: string) => deleteData<void>(`/api/tags/${uuid}/`),
  listThirdPartyProviders: (inventory: string) =>
    fetchData<ThirdPartyProvider[]>(`/api/third-party-providers/?inventory=${encodeURIComponent(inventory)}`),
  lookupBarcodeProduct: (barcode: string, inventory: string, provider: string | null) =>
    postData<BarcodeProduct>("/api/barcodes/lookup/", { barcode, inventory, provider }),
  lookupCode: (identifier: string, inventory: string) =>
    postData<CodeLookupResult>("/api/codes/lookup/", { identifier, inventory }),
  // For a scan URL, which names its inventory: searches only this one, unlike lookupCode.
  lookupCodeInInventory: (identifier: string, inventoryIdentifier: string) =>
    postData<CodeLookupResult>("/api/codes/lookup/", { identifier, inventory_identifier: inventoryIdentifier }),
  // For a label code scan URL (/i/{code}): label codes are unique in the instance, so no inventory is needed.
  lookupLabelCode: (labelCode: string) =>
    postData<CodeLookupResult>("/api/codes/lookup/", { label_code: labelCode }),
  // For labels that were printed in advance. A new entry takes its label with label_code_input instead.
  assignLabel: (labelCode: string, entry: string) =>
    postData<CodeLookupMatch>(`/api/codes/labels/${encodeURIComponent(labelCode)}/assign/`, { entry }),
  /** Only off this entry: somebody can have put the label on something else in the meantime. */
  unassignLabel: (labelCode: string, entry: string) =>
    postData<void>(`/api/codes/labels/${encodeURIComponent(labelCode)}/unassign/`, { entry }),
  magicImport: (inventory: string, image: File, provider: string | null) => {
    const payload = new FormData()
    payload.append("inventory", inventory)
    payload.append("image", image)
    if (provider) payload.append("provider", provider)
    return postData<{ articles: MagicArticleDraft[] }>("/api/entries/magic-import/", payload)
  },
  /** Takes (a negative change) or adds pieces of an article. gone and back are uuids of recorded pieces among them. */
  changeStock: (entry: string, payload: { change: number; gone?: string[]; back?: string[] }) =>
    postData<PiecesState>(`/api/entries/${entry}/stock/`, payload),
  /** With expected_parent, the entry only moves if it is there now. */
  moveEntry: (entry: string, payload: { parent: string | null; expected_parent?: string | null }) =>
    postData<{ uuid: string; parent: string | null; previous_parent: string | null }>(`/api/entries/${entry}/move/`, payload),
  movePiece: (uuid: string, move: "gone" | "back", changeStock: boolean) =>
    postData<PiecesState>(`/api/pieces/${uuid}/${move}/`, { change_stock: changeStock }),
  remove: (kind: EntityPath, uuid: string, queryParams?: Record<string, unknown>) =>
    deleteData<void>(`${entryEndpoint(kind)}${uuid}/`, queryParams),
  removeArticleAttachment: (id: number) =>
    deleteData<void>(`/api/article-attachments/?id=${id}`),
  removeMember: (inventory: string, userUuid: string, queryParams?: Record<string, unknown>) =>
    deleteData<void>(`/api/inventories/${inventory}/members/${userUuid}/`, queryParams),
  changeArticleAttachment: (id: number, changes: { name: string; kind: AttachmentKind }) =>
    patchData<ArticleAttachment>(`/api/article-attachments/?id=${id}`, changes),
  addArticleLink: (entry: string, link: { link: string; name: string; kind: AttachmentKind }) =>
    postData<ArticleAttachment>(`/api/article-attachments/?entry=${encodeURIComponent(entry)}`, link),
  // inventory is a uuid or "all". Names to filter by can be there several times.
  search: (params: URLSearchParams) => fetchData<SearchPageResult>(`/api/search/?${params.toString()}`),
  listSavedFilters: (inventory: string) => fetchData<SavedFilter[]>(`/api/saved-filters/?inventory=${encodeURIComponent(inventory)}`),
  createSavedFilter: (payload: Pick<SavedFilter, "inventory" | "name" | "query" | "is_shared">) => postData<SavedFilter>("/api/saved-filters/", payload),
  updateSavedFilter: (uuid: string, payload: Partial<Pick<SavedFilter, "name" | "query" | "is_shared">>) => patchData<SavedFilter>(`/api/saved-filters/${uuid}/`, payload),
  removeSavedFilter: (uuid: string) => deleteData<void>(`/api/saved-filters/${uuid}/`),
  // request has the parameters of the search and the columns.
  exportSearch: (request: string) => downloadFile(`/api/search/export/?${request}`, "entries.csv"),
  // What the search page offers besides the filters with counts.
  searchFilters: (inventory: string) => fetchData<SearchFilters>(`/api/search/filters/?inventory=${encodeURIComponent(inventory)}`),
  update: async <T>(kind: EntityPath, uuid: string, payload: CreatePayload) => {
    const result = await patchData<EntryRecord>(`${entryEndpoint(kind)}${uuid}/`, toEntryPayload(kind, payload))
    return entryTypeForPath[kind] ? (await getEntry<T>(result.uuid) ?? result as T) : result as T
  },
  updateInventory: (inventory: string, changes: Partial<Pick<Inventory, "name" | "label_code_grouping" | "time_zone">>) =>
    patchData<Inventory>(`/api/inventories/${inventory}/`, changes),
  updatePiece: (uuid: string, changes: Partial<NewPiece>) => patchData<PiecesState>(`/api/pieces/${uuid}/`, changes),
  updateThirdPartyProvider: (uuid: string, payload: { name?: string; api_key?: string }) =>
    patchData<ThirdPartyProvider>(`/api/third-party-providers/${uuid}/`, payload),
  // Only the extension of the file name is sent, because the name itself can contain personal data.
  uploadArticleAttachment: (entry: string, file: File, name: string, kind: AttachmentKind) => {
    const payload = new FormData()
    payload.append("file", file, `file${file.name.match(/\.[^.]+$/)?.[0] ?? ""}`)
    payload.append("name", name)
    payload.append("kind", kind)
    return postData<ArticleAttachment>(`/api/article-attachments/?entry=${encodeURIComponent(entry)}`, payload)
  },
}

export type { EntityPath }
