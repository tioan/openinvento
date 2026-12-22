import type { TFunction } from "i18next"

import { ApiError, deleteData, fetchData, getApiUrl, patchData, postData, putData } from "@/utils/api/base"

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
  name: string
  description: string
  // API path of the cover image, or null.
  cover: string | null
  owner: { uuid: string; username: string; name: string } | null
  edit_mode: EditMode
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
}

export type CollectionItem = {
  uuid: string
  name: string
  type: "article" | "box"
  identifier: string
  image: string | null
  location: string[]
  added_at: string
  // Left out of the public view.
  hidden: boolean
}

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
}

export type CollectionDetail = Collection & {
  entries: CollectionItem[]
  // can_lend: whether the loans module is on, which requests need.
  request_settings: RequestSettings & { can_lend: boolean }
}

/** A visitor's request to borrow an entry, for the people who decide on it. */
export type LoanRequest = {
  uuid: string
  // null once the entry was deleted.
  entry: string | null
  entry_name: string
  quantity: number
  // Whole days, both included.
  starts_on: string
  ends_on: string
  name: string
  email: string
  contact: string
  message: string
  created_at: string
  // "accepted" until it is lent out.
  state: "open" | "accepted" | "declined" | "lent" | "returned" | "cancelled" | "expired"
  answer: string
  decided_at: string | null
  can_accept: boolean
  // Pieces that are free on every day, or null if it can't be accepted.
  free_pieces: number | null
}

export type Candidate = { uuid: string; name: string; type: "article" | "box" }

// What anyone with the public link gets.
export type PublicCollectionEntry = {
  id: string
  name: string
  // API path of the photo, or null.
  image: string | null
  // null while the loans module is disabled.
  availability: "available" | "lent_out" | null
  can_choose_quantity: boolean
}

export type PublicCollection = {
  name: string
  description: string
  // API path of the cover image, or null.
  cover: string | null
  entries: PublicCollectionEntry[]
  // null while visitors can't ask to borrow entries.
  requests: PublicRequestInfo | null
}

export type PublicRequestInfo = { members_decide: boolean; period_info: PeriodInfo; retention_days: number }

/** Whole days on which no piece is free, both included. */
export type BusyPeriod = { starts_on: string; ends_on: string }

export type NewLoanRequest = Pick<LoanRequest, "quantity" | "starts_on" | "ends_on" | "name" | "email" | "contact" | "message"> & {
  // Hidden from people; whoever fills it in is a bot.
  homepage: string
}

/** What a visitor's private link shows. */
export type LoanRequestStatus = Pick<LoanRequest, "entry_name" | "quantity" | "starts_on" | "ends_on" | "answer" | "created_at"> & {
  state: Exclude<LoanRequest["state"], "lent">
  retention_days: number
}

const base = "/api/collections/"

export const collectionsApi = {
  list: (inventory: string) => fetchData<Collection[]>(`${base}?inventory=${encodeURIComponent(inventory)}`),
  // The collections of the entry's inventory, each with has_entry.
  forEntry: (entry: string) => fetchData<Collection[]>(`${base}?entry=${encodeURIComponent(entry)}`),
  get: (uuid: string) => fetchData<CollectionDetail>(`${base}${uuid}/`),
  create: (payload: { inventory: string; name: string; description: string }) =>
    postData<CollectionDetail>(base, payload),
  update: (uuid: string, payload: Partial<Pick<Collection, "name" | "description" | "edit_mode">>) =>
    patchData<CollectionDetail>(`${base}${uuid}/`, payload),
  remove: (uuid: string) => deleteData<void>(`${base}${uuid}/`),
  addEntries: (uuid: string, entries: string[]) => postData<CollectionDetail>(`${base}${uuid}/entries/`, { entries }),
  removeEntry: (uuid: string, entry: string) => deleteData<void>(`${base}${uuid}/entries/${entry}/`),
  transfer: (uuid: string, owner: string) => postData<CollectionDetail>(`${base}${uuid}/transfer/`, { owner }),
  // keepLink: the old public link works again once the new owner makes the collection public.
  takeOver: (uuid: string, keepLink: boolean) =>
    postData<CollectionDetail>(`${base}${uuid}/take-over/`, { keep_link: keepLink }),
  publish: (uuid: string) => putData<CollectionDetail>(`${base}${uuid}/public/`, {}),
  unpublish: (uuid: string) => deleteData<CollectionDetail>(`${base}${uuid}/public/`),
  newPublicLink: (uuid: string) => postData<CollectionDetail>(`${base}${uuid}/public/new-link/`),
  setHidden: (uuid: string, entry: string, hidden: boolean) =>
    patchData<CollectionDetail>(`${base}${uuid}/entries/${entry}/`, { hidden }),
  updateRequestSettings: (uuid: string, settings: Partial<RequestSettings>) =>
    patchData<CollectionDetail>(`${base}${uuid}/public/requests/`, settings),
  requests: (uuid: string) => fetchData<LoanRequest[]>(`${base}${uuid}/requests/`),
  acceptRequest: (uuid: string, request: string, answer: string) =>
    postData<LoanRequest>(`${base}${uuid}/requests/${request}/accept/`, { answer }),
  declineRequest: (uuid: string, request: string, answer: string) =>
    postData<LoanRequest>(`${base}${uuid}/requests/${request}/decline/`, { answer }),
  removeRequest: (uuid: string, request: string) => deleteData<void>(`${base}${uuid}/requests/${request}/`),
  uploadCover: (uuid: string, file: File) => {
    const data = new FormData()
    data.append("cover", file)
    return putData<CollectionDetail>(`${base}${uuid}/cover/`, data)
  },
  removeCover: (uuid: string) => deleteData<CollectionDetail>(`${base}${uuid}/cover/`),
  // Articles and boxes of an inventory, to pick entries from.
  candidates: async (inventory: string) => {
    const query = (type: string) => `/api/entries/?inventory=${encodeURIComponent(inventory)}&type=${type}`
    const [articles, boxes] = await Promise.all([fetchData<Candidate[]>(query("article")), fetchData<Candidate[]>(query("box"))])
    return [...articles, ...boxes]
  },
  coverUrl: (collection: Collection) => (collection.cover ? getApiUrl(collection.cover) : null),

  // Public, for people who are not signed in. 404 while the collection isn't public.
  publicView: (token: string) => fetchData<PublicCollection>(`${base}public/${encodeURIComponent(token)}/`),
  askToBorrow: (token: string, entry: string, request: NewLoanRequest) =>
    postData<{ token: string }>(`${base}public/${encodeURIComponent(token)}/entries/${entry}/requests/`, request),
  busyPeriods: (token: string, entry: string) =>
    fetchData<BusyPeriod[]>(`${base}public/${encodeURIComponent(token)}/entries/${entry}/busy/`),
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

/** The translated text for an error of the collections API, by its code; otherwise the given fallback. */
export function collectionErrorMessage(error: unknown, t: TFunction, fallbackKey: string) {
  if (error instanceof ApiError && error.payload && typeof error.payload === "object") {
    const { code, params } = error.payload as { code?: unknown; params?: Record<string, unknown> }
    if (typeof code === "string") {
      return t(`collections.errors.${code}`, { ...params, defaultValue: t(fallbackKey) })
    }
  }
  return t(fallbackKey)
}
