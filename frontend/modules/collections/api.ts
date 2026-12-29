import type { TFunction } from "i18next"

import type { FilterChoices, FilterValues, ReleasedFilters } from "@/components/filtered-list/filters"
import type { ListActionResult } from "@/slots/slot-manager"
import type { Area } from "@/components/filtered-list/rooms"
import { ApiError, deleteData, fetchData, getApiUrl, patchData, postData, putData } from "@/utils/api/base"
import type { Tag } from "@/utils/api/inventory"

export type EditMode = "shared" | "owner"

export type CollectionPermissions = {
  is_owner: boolean
  can_edit: boolean
  can_take_over: boolean
  // Sees and answers the loan requests of visitors.
  can_decide: boolean
}

export type Collection = {
  uuid: string
  inventory: string
  // The collection this one is part of, or null.
  parent: string | null
  name: string
  description: string
  // API path of the cover image, or null.
  cover: string | null
  owner: { uuid: string; username: string; name: string; image: string | null } | null
  edit_mode: EditMode
  // The rule: articles and boxes with one of these tags belong to it as well.
  rule_tags: string[]
  // With the entries of the collections below it, each once.
  entry_count: number
  permissions: CollectionPermissions
  // Whether the public link works right now; false without an owner.
  is_public: boolean
  // For every member while the link works, otherwise only for the owner.
  public_token: string | null
  // Whether there is a link, working or not.
  has_public_link: boolean
  // Loan requests of visitors that wait for the user's decision.
  open_request_count: number
  created_at: string
  updated_at: string
  // Only when listed with ?entry=.
  has_entry?: boolean
  // It is only there by the rule, so it can't be taken out by hand.
  has_entry_by_rule?: boolean
}

/** The collection below this one that an entry or kit comes from; null for the collection's own. */
export type FromCollection = { uuid: string; name: string } | null

/** What visitors read about borrowing an entry or kit of a collection. */
export type RowNotes = {
  // The note of the entry or kit itself, from the loans module. Empty without one.
  general_note: string
  // The collection says something else, or nothing if its text is empty.
  own_note: boolean
  public_note: string
}

export type CollectionItem = RowNotes & {
  uuid: string
  name: string
  type: "article" | "box"
  identifier: string
  image: string | null
  location: string[]
  added_at: string
  // Left out of the public view.
  hidden: boolean
  // Added by hand; otherwise it is only there by the rule.
  manual: boolean
  // Its tags that are in the rule; empty for entries of a collection below.
  through_tags: string[]
  from_collection: FromCollection
}

export type RuleTag = Pick<Tag, "uuid" | "name" | "color">

/** What is in a kit. */
export type KitContent = { name: string; quantity: number }

/** A kit of the loans module. */
export type KitCandidate = { id: number; name: string; items: KitContent[] }

export type CollectionKit = KitCandidate & RowNotes & { added_at: string; hidden: boolean; from_collection: FromCollection }

export const RETENTION_DAYS = [7, 30, 90] as const

// What visitors learn about the days on which an entry is taken.
export const PERIOD_INFOS = ["none", "check", "calendar"] as const
export type PeriodInfo = (typeof PERIOD_INFOS)[number]

export type RequestSettings = {
  requests_enabled: boolean
  members_decide: boolean
  period_info: PeriodInfo
  // How long a finished request is kept.
  request_retention_days: number
  // Visitors also see the price of what is for sale.
  show_offers: boolean
}

export type CollectionDetail = Collection & {
  start_view: ViewMode
  // Identical entries appear once on the public view, with their identifiers.
  group_identical: boolean
  entries: CollectionItem[]
  // Empty while the loans module is off.
  kits: CollectionKit[]
  // The collections above it, the top one first.
  path: { uuid: string; name: string }[]
  rule_tag_details: RuleTag[]
  // can_lend: whether the loans module is on, which requests need. can_show_offers: whether a module with offers is.
  request_settings: RequestSettings & { can_lend: boolean; can_show_offers: boolean }
  // What visitors can filter by, and what can be released. Only for the owner.
  filter_settings: (ReleasedFilters & { choices: FilterChoices }) | null
}

// "accepted" until it is lent out.
export type RequestState = "open" | "accepted" | "declined" | "lent" | "returned" | "cancelled" | "expired"

/** One entry or kit of a request. */
export type LoanRequestItem = {
  id: number
  // null for a kit, and once the entry was deleted.
  entry: string | null
  kit_id: number | null
  // Of the entry or kit.
  entry_name: string
  // Which entry it is and where it is today; null and empty for a kit and once the entry is gone.
  identifier: string | null
  location: string[]
  quantity: number
  // Whole days, both included.
  starts_on: string
  ends_on: string
  state: RequestState
  can_accept: boolean
  // Pieces that are free on every day, next to the items before it, or null if it can't be accepted.
  free_pieces: number | null
}

/** A visitor's request to borrow entries, for the people who decide on it. */
export type LoanRequest = {
  uuid: string
  items: LoanRequestItem[]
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
  // Whether at least one item can be accepted, or all of them if the visitor needs everything.
  can_accept: boolean
}

export type Candidate = { uuid: string; name: string; type: "article" | "box" }

// What anyone with the public link gets.
type PublicItem = {
  id: string
  name: string
  // null while the loans module is disabled.
  availability: "available" | "lent_out" | null
  // From a module that offers it, see registerPublicOffer(), or null.
  offer: object | null
  // What to know about borrowing it, or "".
  note: string
}

export type PublicCollectionEntry = PublicItem & FilterValues & {
  // The id of one of the areas of the page, or null.
  area: string | null
  // Addresses for photoUrl(), the image of the entry first.
  photos: string[]
  can_choose_quantity: boolean
  // All three are null while the owner doesn't let identical entries appear once. group is the same for identical
  // entries, identifier only tells those apart, quantity is the number of pieces of this entry.
  group: string | null
  identifier: string | null
  quantity: number | null
  items?: undefined
}

export type PublicCollectionKit = PublicItem & {
  // entry is the id of the entry on the page, or null if it isn't there itself.
  items: (KitContent & { entry: string | null })[]
  can_choose_quantity?: undefined
  group?: undefined
  identifier?: undefined
  quantity?: undefined
}

/** What visitors can ask for: an entry, or a kit if it has items. */
export type PublicOffer = PublicCollectionEntry | PublicCollectionKit

export type PublicCollection = {
  name: string
  description: string
  // API path of the cover image, or null.
  cover: string | null
  entries: PublicCollectionEntry[]
  kits: PublicCollectionKit[]
  // null while visitors can't ask to borrow entries.
  requests: PublicRequestInfo | null
  // What the offers have in common, or null while the owner doesn't show them.
  offers: object | null
  // The released areas with something on the page, parents before their children.
  areas: Area[]
  // How the page shows the entries until the visitor switches.
  start_view: ViewMode
}

export type ViewMode = "cards" | "table"

// today: the first day that can be chosen.
export type PublicRequestInfo = { members_decide: boolean; period_info: PeriodInfo; retention_days: number; today: string }

/** Whole days on which no piece is free, both included. */
export type BusyPeriod = { starts_on: string; ends_on: string }

export type NewLoanRequest = Pick<LoanRequest, "needs_everything" | "name" | "email" | "contact" | "message"> & {
  // The entries and kits by their id in the public view.
  items: (Pick<LoanRequestItem, "quantity" | "starts_on" | "ends_on"> & ({ entry: string } | { kit: string }))[]
  // Hidden from people; whoever fills it in is a bot.
  homepage: string
}

/** What a visitor's private link shows. */
export type LoanRequestStatus = Pick<LoanRequest, "needs_everything" | "answer" | "created_at"> & {
  items: (Pick<LoanRequestItem, "entry_name" | "identifier" | "quantity" | "starts_on" | "ends_on"> & {
    // The released rooms around it. Like identifier, only what the public page says right now.
    room: string[]
    state: Exclude<RequestState, "lent">
  })[]
  state: Exclude<RequestState, "lent">
  retention_days: number
}

// A collection as an instance administrator sees it, member of its inventory or not.
export type AdministeredCollection = {
  uuid: string
  name: string
  inventory: string
  owner: Collection["owner"]
  is_public: boolean
}

export type CollectionAdministration = {
  // Those without an owner first.
  collections: AdministeredCollection[]
  inventories: { uuid: string; name: string; members: NonNullable<Collection["owner"]>[] }[]
}

// A text that is left out stays as it is.
export type RowNoteChange = Pick<RowNotes, "own_note"> & Partial<Pick<RowNotes, "public_note">>

const base = "/api/collections/"

export const collectionsApi = {
  list: (inventory: string) => fetchData<Collection[]>(`${base}?inventory=${encodeURIComponent(inventory)}`),
  // The collections of the entry's inventory, each with has_entry.
  forEntry: (entry: string) => fetchData<Collection[]>(`${base}?entry=${encodeURIComponent(entry)}`),
  get: (uuid: string) => fetchData<CollectionDetail>(`${base}${uuid}/`),
  create: (payload: { inventory: string; name: string; description: string; parent?: string }) =>
    postData<CollectionDetail>(base, payload),
  update: (uuid: string, payload: Partial<Pick<Collection, "name" | "description" | "edit_mode" | "parent" | "rule_tags">>) =>
    patchData<CollectionDetail>(`${base}${uuid}/`, payload),
  remove: (uuid: string) => deleteData<void>(`${base}${uuid}/`),
  addEntries: (uuid: string, entries: string[]) => postData<CollectionDetail>(`${base}${uuid}/entries/`, { entries }),
  removeEntries: (uuid: string, entries: string[]) => postData<ListActionResult>(`${base}${uuid}/entries/remove/`, { entries }),
  removeEntry: (uuid: string, entry: string) => deleteData<void>(`${base}${uuid}/entries/${entry}/`),
  // The kits of the collection's inventory.
  /** Whether a new collection of the user is public at once. */
  startsPublic: async (inventory: string) =>
    (await fetchData<{ is_public: boolean }>(`${base}defaults/?inventory=${encodeURIComponent(inventory)}`)).is_public,
  kitCandidates: (uuid: string) => fetchData<KitCandidate[]>(`${base}${uuid}/kits/candidates/`),
  addKits: (uuid: string, kits: number[]) => postData<CollectionDetail>(`${base}${uuid}/kits/`, { kits }),
  removeKit: (uuid: string, kit: number) => deleteData<void>(`${base}${uuid}/kits/${kit}/`),
  setKitHidden: (uuid: string, kit: number, hidden: boolean) =>
    patchData<CollectionDetail>(`${base}${uuid}/kits/${kit}/`, { hidden }),
  setKitNote: (uuid: string, kit: number, note: RowNoteChange) => patchData<CollectionDetail>(`${base}${uuid}/kits/${kit}/`, note),
  transfer: (uuid: string, owner: string) => postData<CollectionDetail>(`${base}${uuid}/transfer/`, { owner }),
  // keepLink: the old public link works again once the new owner makes the collection public.
  takeOver: (uuid: string, keepLink: boolean) =>
    postData<CollectionDetail>(`${base}${uuid}/take-over/`, { keep_link: keepLink }),
  publish: (uuid: string) => putData<CollectionDetail>(`${base}${uuid}/public/`, {}),
  unpublish: (uuid: string) => deleteData<CollectionDetail>(`${base}${uuid}/public/`),
  newPublicLink: (uuid: string) => postData<CollectionDetail>(`${base}${uuid}/public/new-link/`),
  setHidden: (uuid: string, entry: string, hidden: boolean) =>
    patchData<CollectionDetail>(`${base}${uuid}/entries/${entry}/`, { hidden }),
  setEntryNote: (uuid: string, entry: string, note: RowNoteChange) => patchData<CollectionDetail>(`${base}${uuid}/entries/${entry}/`, note),
  updateRequestSettings: (uuid: string, settings: Partial<RequestSettings>) =>
    patchData<CollectionDetail>(`${base}${uuid}/public/requests/`, settings),
  updateFilters: (uuid: string, filters: ReleasedFilters) =>
    patchData<CollectionDetail>(`${base}${uuid}/public/filters/`, filters),
  updateStartView: (uuid: string, start_view: ViewMode) =>
    patchData<CollectionDetail>(`${base}${uuid}/public/view/`, { start_view }),
  setGroupIdentical: (uuid: string, group_identical: boolean) =>
    patchData<CollectionDetail>(`${base}${uuid}/public/view/`, { group_identical }),
  requests: (uuid: string) => fetchData<LoanRequest[]>(`${base}${uuid}/requests/`),
  // The items that aren't named are declined.
  acceptRequest: (uuid: string, request: string, items: number[], answer: string) =>
    postData<LoanRequest>(`${base}${uuid}/requests/${request}/accept/`, { items, answer }),
  declineRequest: (uuid: string, request: string, answer: string) =>
    postData<LoanRequest>(`${base}${uuid}/requests/${request}/decline/`, { answer }),
  removeRequest: (uuid: string, request: string) => deleteData<void>(`${base}${uuid}/requests/${request}/`),
  uploadCover: (uuid: string, file: File) => {
    const data = new FormData()
    data.append("cover", file)
    return putData<CollectionDetail>(`${base}${uuid}/cover/`, data)
  },
  removeCover: (uuid: string) => deleteData<CollectionDetail>(`${base}${uuid}/cover/`),
  tags: (inventory: string) => fetchData<Tag[]>(`/api/tags/?inventory=${encodeURIComponent(inventory)}`),
  // Articles and boxes of an inventory, to pick entries from.
  candidates: async (inventory: string) => {
    const query = (type: string) => `/api/entries/?inventory=${encodeURIComponent(inventory)}&type=${type}`
    const [articles, boxes] = await Promise.all([fetchData<Candidate[]>(query("article")), fetchData<Candidate[]>(query("box"))])
    return [...articles, ...boxes]
  },
  coverUrl: (collection: Collection) => (collection.cover ? getApiUrl(collection.cover) : null),

  // For instance administrators.
  administration: () => fetchData<CollectionAdministration>(`${base}administration/`),
  assignOwner: (uuid: string, owner: string) =>
    postData<AdministeredCollection>(`${base}administration/${uuid}/owner/`, { owner }),

  // Public, for people who are not signed in. 404 while the collection isn't public.
  publicView: (token: string) => fetchData<PublicCollection>(`${base}public/${encodeURIComponent(token)}/`),
  askToBorrow: (token: string, request: NewLoanRequest) =>
    postData<{ token: string }>(`${base}public/${encodeURIComponent(token)}/requests/`, request),
  busyPeriods: (token: string, kind: "entries" | "kits", id: string) =>
    fetchData<BusyPeriod[]>(`${base}public/${encodeURIComponent(token)}/${kind}/${id}/busy/`),
  requestStatus: (token: string) => fetchData<LoanRequestStatus>(`${base}public-requests/${encodeURIComponent(token)}/`),
  withdrawRequest: (token: string) => deleteData<void>(`${base}public-requests/${encodeURIComponent(token)}/`),
}

/** The address of the public view, to pass on. */
export function publicCollectionUrl(token: string) {
  return `${window.location.origin}/public/collections/${token}`
}

/** The address of a visitor's private link to their request. */
export function publicRequestUrl(token: string) {
  return `${window.location.origin}/public/collections/requests/${token}`
}

type ErrorPayload = { code?: unknown; params?: Record<string, unknown> }

function errorPayload(error: unknown): ErrorPayload | null {
  return error instanceof ApiError && error.payload && typeof error.payload === "object" ? error.payload : null
}

/** One of several items that couldn't be requested or booked. The index is its place in the call. */
export type RefusedItem = { index: number; available?: number }

/** The items an error names, or an empty list. */
export function refusedItems(error: unknown): RefusedItem[] {
  const items = errorPayload(error)?.params?.items
  return Array.isArray(items) ? items as RefusedItem[] : []
}

export const isNotAvailable = (error: unknown) => errorPayload(error)?.code === "entries_not_available"

/** The translated text for an error of the collections API, by its code; otherwise the given fallback. */
export function collectionErrorMessage(error: unknown, t: TFunction, fallbackKey: string) {
  const payload = errorPayload(error)
  return typeof payload?.code === "string"
    ? t(`collections.errors.${payload.code}`, { ...payload.params, defaultValue: t(fallbackKey) })
    : t(fallbackKey)
}
