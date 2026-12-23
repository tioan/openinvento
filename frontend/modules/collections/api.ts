import type { TFunction } from "i18next"

import type { Tag } from "@/utils/api/inventory"
import { ApiError, deleteData, fetchData, getApiUrl, patchData, postData, putData } from "@/utils/api/base"

export type EditMode = "shared" | "owner"

export type CollectionPermissions = {
  is_owner: boolean
  can_edit: boolean
  can_take_over: boolean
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
  owner: { uuid: string; username: string; name: string } | null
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
  created_at: string
  updated_at: string
  // Only when listed with ?entry=.
  has_entry?: boolean
  // It is only there by the rule, so it can't be taken out by hand.
  has_entry_by_rule?: boolean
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
  // Added by hand; otherwise it is only there by the rule.
  manual: boolean
  // Its tags that are in the rule; empty for entries of a collection below.
  through_tags: string[]
  // The collection below this one that the entry comes from; null for its own entries.
  from_collection: { uuid: string; name: string } | null
}

export type RuleTag = Pick<Tag, "uuid" | "name" | "color">

export type CollectionDetail = Collection & {
  entries: CollectionItem[]
  // The collections above it, the top one first.
  path: { uuid: string; name: string }[]
  rule_tag_details: RuleTag[]
}

export type Candidate = { uuid: string; name: string; type: "article" | "box" }

// What anyone with the public link gets.
export type PublicCollectionEntry = {
  id: string
  name: string
  // API path of the photo, or null.
  image: string | null
}

export type PublicCollection = {
  name: string
  description: string
  // API path of the cover image, or null.
  cover: string | null
  entries: PublicCollectionEntry[]
}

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

  // Public, for people who are not signed in. 404 while the collection isn't public.
  publicView: (token: string) => fetchData<PublicCollection>(`${base}public/${encodeURIComponent(token)}/`),
}

/** The address of the public view, to pass on. */
export function publicCollectionUrl(token: string) {
  return `${window.location.origin}/public/collections/${token}`
}

/** The translated text for an error of the collections API, by its code; otherwise the given fallback. */
export function collectionErrorMessage(error: unknown, t: TFunction, fallbackKey: string) {
  if (error instanceof ApiError && error.payload && typeof error.payload === "object") {
    const code = (error.payload as { code?: unknown }).code
    if (typeof code === "string") {
      return t(`collections.errors.${code}`, { defaultValue: t(fallbackKey) })
    }
  }
  return t(fallbackKey)
}
