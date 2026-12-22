import type { TFunction } from "i18next"

import { ApiError, deleteData, fetchData, getApiUrl, patchData, postData } from "@/utils/api/base"

import { formatDays } from "./dates"

export type Loan = {
  id: number
  entry: string
  entry_name: string
  entry_type: "article" | "box"
  lent_by: string | null
  quantity: number
  lent_at: string
  due_at: string | null
  returned_at: string | null
  notes: string
  // The loans of a kit that was lent out share this id and name.
  kit_loan: number | null
  kit_name: string | null
}

export type KitItem = { entry: string; entry_name: string; entry_type: "article" | "box"; quantity: number }

/** Entries that are lent out together. */
export type Kit = { id: number; inventory: string; name: string; items: KitItem[] }

export type KitPayload = { name: string; items: Pick<KitItem, "entry" | "quantity">[] }

/** An article or box that is chosen to be lent out or reserved. */
export type ItemLine = Pick<Loan, "entry" | "entry_name" | "entry_type" | "quantity">

/** A chosen line that isn't free; index is its place in the request. */
export type MissingItem = { index: number; name: string; available: number }

type LinePayload = Pick<ItemLine, "entry" | "quantity">

export type Reservation = {
  id: number
  entry: string
  entry_name: string
  entry_type: "article" | "box"
  quantity: number
  // First and last day, both included, as "2027-05-01".
  starts_on: string
  ends_on: string
  // Empty for reservations of other members.
  notes: string
  is_own: boolean
  can_change: boolean
  // Null for reservations of other members, unless the inventory shows the names.
  reserved_by_name: string | null
  created_at: string
}

/** A loan or reservation in the calendar. */
export type CalendarItem = {
  kind: "loan" | "reservation"
  id: number
  entry: string
  entry_name: string
  entry_type: "article" | "box"
  quantity: number
  starts_on: string
  // Null for an open loan without a due date.
  ends_on: string | null
  // The last day to show: open loans without a due date and overdue ones run until today.
  last_day: string
  returned: boolean
  overdue: boolean
  notes: string
  is_own: boolean
  can_change: boolean
  user_name: string | null
}

export type LoanSettings = { show_names: boolean }

export const loansApi = {
  list: () => fetchData<Loan[]>("/api/loans/"),
  create: (payload: {
    entry: string
    quantity: number
    due_at: string | null
    notes: string
  }) => postData<Loan>("/api/loans/", payload),
  // Several entries at once: all of them, or none if one isn't free.
  lendSeveral: (payload: { items: LinePayload[]; due_at: string | null; notes: string }) =>
    postData<Loan[]>("/api/loans/lend/", payload),
  return: (id: number) => postData<Loan>(`/api/loans/${id}/return/`),
  returnKit: (kitLoan: number) => postData<Loan[]>(`/api/loans/kit-loans/${kitLoan}/return/`),
  listKits: (inventory: string) => fetchData<Kit[]>(`/api/loans/kits/?inventory=${encodeURIComponent(inventory)}`),
  createKit: (inventory: string, kit: KitPayload) => postData<Kit>("/api/loans/kits/", { inventory, ...kit }),
  updateKit: (id: number, kit: KitPayload) => patchData<Kit>(`/api/loans/kits/${id}/`, kit),
  deleteKit: (id: number) => deleteData<void>(`/api/loans/kits/${id}/`),
  lendKit: (id: number, payload: { due_at: string | null; notes: string }) => postData<Loan[]>(`/api/loans/kits/${id}/lend/`, payload),
  returnSeveral: (loans: number[]) => postData<Loan[]>("/api/loans/return/", { loans }),
  listReservations: (inventory: string) =>
    fetchData<Reservation[]>(`/api/loans/reservations/?inventory=${encodeURIComponent(inventory)}`),
  reserve: (payload: Pick<Reservation, "entry" | "quantity" | "starts_on" | "ends_on" | "notes">) =>
    postData<Reservation>("/api/loans/reservations/", payload),
  reserveSeveral: (payload: { items: LinePayload[] } & Pick<Reservation, "starts_on" | "ends_on" | "notes">) =>
    postData<Reservation[]>("/api/loans/reservations/reserve/", payload),
  cancelReservation: (id: number) => postData<void>(`/api/loans/reservations/${id}/cancel/`),
  lendReservation: (id: number) => postData<Loan>(`/api/loans/reservations/${id}/lend/`),
  // All of them, or none if one can't be cancelled or lent out.
  cancelReservations: (reservations: number[]) => postData<void>("/api/loans/reservations/cancel/", { reservations }),
  lendReservations: (reservations: number[]) => postData<Loan[]>("/api/loans/reservations/lend/", { reservations }),
  getSettings: (inventory: string) => fetchData<LoanSettings>(`/api/loans/settings/${inventory}/`),
  updateSettings: (inventory: string, settings: Partial<LoanSettings>) =>
    patchData<LoanSettings>(`/api/loans/settings/${inventory}/`, settings),
  calendar: (inventory: string, from: string, to: string) =>
    fetchData<CalendarItem[]>(`/api/loans/calendar/${inventory}/?from=${from}&to=${to}`),
  getFeed: (inventory: string) => fetchData<{ created_at: string | null }>(`/api/loans/feed/${inventory}/`),
  // The link is only known now; the server keeps no copy of it.
  createFeed: (inventory: string) =>
    postData<{ path: string }>(`/api/loans/feed/${inventory}/`).then(({ path }) => new URL(getApiUrl(path), window.location.origin).href),
  revokeFeed: (inventory: string) => deleteData<void>(`/api/loans/feed/${inventory}/`),
}

// The server answers in English with a code; these are translated, everything else gets the fallback text.
const ERROR_CODES = ["entry_not_available", "entries_not_available", "entry_reserved", "reservation_closed", "reservation_not_due", "kit_item_not_available", "kit_empty"]

type ErrorPayload = { code?: string; params?: { available?: number; from?: string; item?: string; items?: MissingItem[] } }

const errorPayload = (reason: unknown) => reason instanceof ApiError ? reason.payload as ErrorPayload | null : null

/** The chosen lines that aren't free, if that is why several couldn't be booked together. */
export function missingItems(reason: unknown): MissingItem[] {
  const payload = errorPayload(reason)
  return payload?.code === "entries_not_available" ? payload.params?.items ?? [] : []
}

export const quantityName = ({ entry_name, quantity }: Pick<ItemLine, "entry_name" | "quantity">) =>
  quantity > 1 ? `${entry_name} × ${quantity}` : entry_name

export function loanErrorMessage(t: TFunction, language: string, reason: unknown, fallbackKey: string) {
  const payload = errorPayload(reason)
  if (!payload?.code || !ERROR_CODES.includes(payload.code)) return t(fallbackKey)
  if (payload.code === "entry_not_available" && payload.params?.available) {
    return t("loans.errors.codes.entry_not_available_quantity", { available: payload.params.available })
  }
  const items = missingItems(reason).map(({ name, available }) => available > 0 ? `${name} (${t("loans.missing.some", { available })})` : name)
  return t(`loans.errors.codes.${payload.code}`, {
    item: payload.params?.item ?? "",
    available: payload.params?.available ?? 0,
    items: new Intl.ListFormat(language).format(items),
    date: payload.params?.from ? formatDays(language, payload.params.from, payload.params.from) : "",
  })
}
