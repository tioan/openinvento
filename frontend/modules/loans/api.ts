import type { TFunction } from "i18next"

import { ApiError, deleteData, fetchData, getApiUrl, patchData, postData, putData } from "@/utils/api/base"

import { formatDays } from "./dates"
import type { ReturnNote } from "./return-notes"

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
  checks: LoanCheck[]
  // What was noticed when it came back.
  return_note: string
  photos: LoanPhoto[]
}

/** A stored photo of a return. The address is relative to the API. */
export type LoanPhoto = { id: number; url: string }

export type ChecklistKind = "lend" | "return"

// A problem can only be recorded on return.
export type LoanCheckState = "open" | "done" | "problem"

/** The answer to one item of a checklist, stored with the loan. */
export type LoanCheck = {
  id: number
  kind: ChecklistKind
  text: string
  required: boolean
  state: LoanCheckState
  note: string
  recorded_at: string
  resolved_at: string | null
}

export type ChecklistItem = {
  id: number
  text: string
  required: boolean
  // Whether a problem keeps the returned pieces from being lent out. Only for returning.
  blocks_lending: boolean
}

/** A problem found on return that nobody has resolved yet. */
export type Problem = {
  id: number
  // Problems of the same return share it, and its note and photos.
  loan: number
  entry: string
  entry_name: string
  quantity: number
  text: string
  note: string
  blocks_lending: boolean
  recorded_at: string
  is_own: boolean
  // Null for other members, unless the inventory shows the names.
  recorded_by_name: string | null
  recorded_by_image: string | null
  return_note: string
  photos: LoanPhoto[]
}

/** Where a checklist applies: exactly one of the three. */
export type ChecklistPlace = { inventory: string } | { category: string } | { entry: string }

export type Checklist = {
  id: number
  kind: ChecklistKind
  inventory: string | null
  category: string | null
  category_name: string | null
  entry: string | null
  entry_name: string | null
  // Whether the list that would apply without this one is used too.
  add_general: boolean
  items: ChecklistItem[]
}

export type ChecklistPayload = { add_general: boolean; items: Omit<ChecklistItem, "id">[] }

/** What is about to be lent out or returned. */
export type ChecklistTarget = { entry?: string | string[]; kit?: number | number[] } | { loan: number[] } | { kit_loan: number }

export type ApplicableChecklist = {
  entry: string
  entry_name: string
  // Set when several loans are returned, since the same article may come back from two of them.
  loan: number | null
  items: ChecklistItem[]
  problems: Problem[]
}

export type ChecklistAnswer = Pick<ApplicableChecklist, "entry" | "loan"> & { item: number; state: LoanCheckState; note: string }

export type KitItem = { entry: string; entry_name: string; entry_type: "article" | "box"; quantity: number }

/** What to know about borrowing an entry or kit: one note for the visitors of public pages, one for the members only. */
export type LendingNotes = { public_note: string; internal_note: string }

/** The notes of an entry with what the user may do: change them, and change what visitors see. */
export type EntryLendingNotes = LendingNotes & { can_edit: boolean; can_publish: boolean }

/** Entries that are lent out together. */
export type Kit = LendingNotes & { id: number; inventory: string; name: string; items: KitItem[] }

// A note that is left out stays as it is.
export type KitPayload = Partial<LendingNotes> & { name: string; items: Pick<KitItem, "entry" | "quantity">[] }

/** An article or box that is chosen for a kit, or to be lent out or reserved, or a whole kit. */
export type ItemLine = Pick<Loan, "entry_name" | "quantity"> & {
  // The uuid of the article or box, or the id of the kit.
  entry: string
  entry_type: "article" | "box" | "kit"
}

/** Something chosen that isn't free. Of a kit, the name says which of its items. */
export type MissingItem = { name: string; available: number }

type LinePayload = Pick<ItemLine, "entry" | "quantity">

type SeveralPayload = { items: LinePayload[]; kits: number[] }

const isKit = (line: ItemLine) => line.entry_type === "kit"

/** The chosen lines as the server takes them. */
export const severalPayload = (lines: ItemLine[]): SeveralPayload => ({
  items: lines.filter((line) => !isKit(line)).map(({ entry, quantity }) => ({ entry, quantity })),
  kits: lines.filter(isKit).map((line) => Number(line.entry)),
})

export type Reservation = {
  id: number
  entry: string
  entry_name: string
  entry_type: "article" | "box"
  // Which entry it is and the places around it, the outermost first.
  identifier: string | null
  location: string[]
  quantity: number
  // First and last day, both included, as "2027-05-01".
  starts_on: string
  ends_on: string
  // Empty for reservations of other members.
  notes: string
  is_own: boolean
  // Whether the user may cancel it.
  can_change: boolean
  // Whether the user may turn it into a loan. For another member only if it comes from an accepted request.
  can_lend: boolean
  // Whether it then is the loan of the other member, whose name is known.
  hands_out: boolean
  // Null for reservations of other members, unless the inventory shows the names.
  reserved_by_name: string | null
  reserved_by_image: string | null
  // The reservations of a reserved kit share this id and name.
  kit_loan: number | null
  kit_name: string | null
  created_at: string
}

export type RequestState = "open" | "accepted" | "declined" | "lent" | "returned" | "cancelled" | "expired"

/** One entry or kit that a member asks for. */
export type ReservationRequestItem = {
  id: number
  // Null for a kit, and once the entry is gone.
  entry: string | null
  kit: number | null
  name: string
  quantity: number
  state: RequestState
  can_accept: boolean
  // Null if it can't be accepted, or the user doesn't decide.
  free_pieces: number | null
  // What it became once it was accepted, several for a kit.
  reservations: number[]
}

/** A member without the right to lend asks for something. Only they and those who decide see it. */
export type ReservationRequest = {
  id: number
  inventory: string
  items: ReservationRequestItem[]
  starts_on: string
  ends_on: string
  message: string
  // It can only be accepted as a whole.
  needs_everything: boolean
  state: RequestState
  answer: string
  created_at: string
  decided_at: string | null
  is_own: boolean
  // Whether the user can answer it now.
  can_decide: boolean
  can_accept: boolean
  requested_by_name: string
  requested_by_image: string | null
}

/** An open loan of an entry, as every member of its inventory sees it. */
export type EntryLoan = Pick<Loan, "id" | "quantity" | "lent_at" | "due_at" | "kit_name"> & {
  // Empty for loans of other members.
  notes: string
  is_own: boolean
  // Whether the user may return it.
  can_change: boolean
  // Null for loans of other members, unless the inventory shows the names.
  lent_by_name: string | null
  lent_by_image: string | null
}

/** An open request for an entry, alone or as part of a kit. */
export type EntryRequest = Pick<ReservationRequest, "id" | "starts_on" | "ends_on" | "is_own" | "requested_by_name" | "requested_by_image"> & {
  quantity: number
  kit_name: string | null
}

/** What is out and reserved of one entry. */
export type EntryLoans = {
  // The pieces that are neither lent out nor reserved today.
  free: number
  loans: EntryLoan[]
  // The running and the coming ones, of all members.
  reservations: Reservation[]
  // Whether members without the right to lend can ask for it.
  can_ask: boolean
  notes: EntryLendingNotes
  // What waits for an answer: the own requests, and those of others for whoever decides.
  requests: EntryRequest[]
}

/** A loan, a reservation or an open request in the calendar. Requests are only there for the member and whoever decides. */
export type CalendarItem = {
  kind: "loan" | "reservation" | "request"
  // Of a request, all items of a kit have the same.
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
  user_image: string | null
}

/** How many days before the first day or the due date members are reminded. 0 turns the reminders off. */
export const REMINDER_DAYS = [0, 1, 2, 3, 7] as const

export type LoanSettings = {
  show_names: boolean
  lending_checklists: boolean
  return_checklists: boolean
  // Whether every return asks for a note and photos.
  ask_on_return: boolean
  // Whether everybody gives back and cancels only their own.
  only_own_returns: boolean
  // Whether members without the right to lend can ask for something.
  members_can_ask: boolean
  only_admins_decide: boolean
  // Whether the member can't turn an accepted request into a loan themselves.
  only_editors_hand_out: boolean
  reminder_days: (typeof REMINDER_DAYS)[number]
}

/** The switch for each kind of checklist. */
export const CHECKLIST_SETTINGS = { lend: "lending_checklists", return: "return_checklists" } as const satisfies Record<ChecklistKind, keyof LoanSettings>

// The loans of an entry changed. The detail is the uuid of the entry.
const LOANS_CHANGED_EVENT = "openinvento:loans-changed"

export const announceLoans = (entry: string) => window.dispatchEvent(new CustomEvent(LOANS_CHANGED_EVENT, { detail: entry }))

/** Calls back when the loans of the entry change somewhere on the page. Returns how to stop that. */
export function onLoansChanged(entry: string, callback: () => void) {
  const listener = (event: Event) => { if ((event as CustomEvent<string>).detail === entry) callback() }
  window.addEventListener(LOANS_CHANGED_EVENT, listener)
  return () => window.removeEventListener(LOANS_CHANGED_EVENT, listener)
}

export const loansApi = {
  list: () => fetchData<Loan[]>("/api/loans/"),
  ofEntry: (entry: string) => fetchData<EntryLoans>(`/api/loans/entries/${entry}/`),
  create: (payload: {
    entry: string
    quantity: number
    due_at: string | null
    notes: string
    checklist: ChecklistAnswer[]
    // Refuse it if the pieces are only taken by other loans.
    only_free?: boolean
  }) => postData<Loan>("/api/loans/", payload),
  delete: (id: number) => deleteData<void>(`/api/loans/${id}/`),
  // A note that is left out stays as it is.
  setNotes: (entry: string, notes: Partial<LendingNotes>) => putData<EntryLendingNotes>(`/api/loans/entries/${entry}/notes/`, notes),
  // Of all entries of the inventory that have a note.
  listNotes: (inventory: string) => fetchData<(LendingNotes & { entry: string })[]>(`/api/loans/notes/${inventory}/`),
  // Several entries and kits at once: all of them, or none if one isn't free.
  lendSeveral: (payload: SeveralPayload & { due_at: string | null; notes: string; checklist: ChecklistAnswer[] }) =>
    postData<Loan[]>("/api/loans/lend/", payload),
  // Of the notes, only the text is sent. The photos follow once it is returned, see addPhotos().
  return: (id: number, checklist: ChecklistAnswer[], notes: ReturnNote[]) =>
    postData<Loan>(`/api/loans/${id}/return/`, { checklist, return_note: notes.at(0)?.note ?? "" }),
  returnKit: (kitLoan: number, checklist: ChecklistAnswer[], notes: ReturnNote[]) =>
    postData<Loan[]>(`/api/loans/kit-loans/${kitLoan}/return/`, { checklist, return_notes: notes.map(({ entry, note }) => ({ entry, note })) }),
  setReturnNote: (id: number, return_note: string) => patchData<Loan>(`/api/loans/${id}/`, { return_note }),
  addPhoto: (id: number, file: File) => {
    const data = new FormData()
    data.append("image", file)
    return postData<LoanPhoto>(`/api/loans/${id}/photos/`, data)
  },
  deletePhoto: (id: number) => deleteData<void>(`/api/loans/photos/${id}/`),
  listKits: (inventory: string) => fetchData<Kit[]>(`/api/loans/kits/?inventory=${encodeURIComponent(inventory)}`),
  createKit: (inventory: string, kit: KitPayload) => postData<Kit>("/api/loans/kits/", { inventory, ...kit }),
  updateKit: (id: number, kit: KitPayload) => patchData<Kit>(`/api/loans/kits/${id}/`, kit),
  deleteKit: (id: number) => deleteData<void>(`/api/loans/kits/${id}/`),
  lendKit: (id: number, payload: { due_at: string | null; notes: string; checklist: ChecklistAnswer[] }) => postData<Loan[]>(`/api/loans/kits/${id}/lend/`, payload),
  returnSeveral: (loans: number[], checklist: ChecklistAnswer[], notes: ReturnNote[]) =>
    postData<Loan[]>("/api/loans/return/", { loans, checklist, return_notes: notes.map(({ loan, note }) => ({ loan, note })) }),
  listReservations: (inventory: string) =>
    fetchData<Reservation[]>(`/api/loans/reservations/?inventory=${encodeURIComponent(inventory)}`),
  reserve: (payload: Pick<Reservation, "entry" | "quantity" | "starts_on" | "ends_on" | "notes">) =>
    postData<Reservation>("/api/loans/reservations/", payload),
  reserveSeveral: (payload: SeveralPayload & Pick<Reservation, "starts_on" | "ends_on" | "notes">) =>
    postData<Reservation[]>("/api/loans/reservations/reserve/", payload),
  cancelReservation: (id: number) => postData<void>(`/api/loans/reservations/${id}/cancel/`),
  // All of them, or none if one can't be cancelled or lent out.
  cancelReservations: (reservations: number[]) => postData<void>("/api/loans/reservations/cancel/", { reservations }),
  lendReservations: (reservations: number[], checklist: ChecklistAnswer[]) =>
    postData<Loan[]>("/api/loans/reservations/lend/", { reservations, checklist }),
  lendReservation: (id: number, checklist: ChecklistAnswer[]) => postData<Loan>(`/api/loans/reservations/${id}/lend/`, { checklist }),
  listRequests: (inventory: string) => fetchData<ReservationRequest[]>(`/api/loans/requests/?inventory=${encodeURIComponent(inventory)}`),
  ask: (payload: SeveralPayload & Pick<ReservationRequest, "inventory" | "starts_on" | "ends_on" | "message" | "needs_everything">) =>
    postData<ReservationRequest>("/api/loans/requests/", payload),
  // Withdraws an open one, or takes a finished one off the list.
  removeRequest: (id: number) => deleteData<void>(`/api/loans/requests/${id}/`),
  // The items that aren't chosen are declined.
  acceptRequest: (id: number, items: number[], answer: string) => postData<ReservationRequest>(`/api/loans/requests/${id}/accept/`, { items, answer }),
  declineRequest: (id: number, answer: string) => postData<ReservationRequest>(`/api/loans/requests/${id}/decline/`, { answer }),
  listChecklists: (inventory: string) => fetchData<Checklist[]>(`/api/loans/checklists/?inventory=${encodeURIComponent(inventory)}`),
  createChecklist: (checklist: ChecklistPayload & { kind: ChecklistKind } & Partial<ChecklistPlace>) => postData<Checklist>("/api/loans/checklists/", checklist),
  updateChecklist: (id: number, checklist: ChecklistPayload) => patchData<Checklist>(`/api/loans/checklists/${id}/`, checklist),
  deleteChecklist: (id: number) => deleteData<void>(`/api/loans/checklists/${id}/`),
  listProblems: (filter: { inventory: string } | { entry: string }) =>
    fetchData<Problem[]>(`/api/loans/problems/?${new URLSearchParams(filter)}`),
  resolveProblem: (id: number) => postData<void>(`/api/loans/problems/${id}/resolve/`),
  // With includeAll, a return also names what has no checklist, to ask for a note.
  applicableChecklists: (kind: ChecklistKind, target: ChecklistTarget, includeAll = false) => {
    const params = Object.entries(target).flatMap(([name, values]) => [values].flat().map((value) => [name, `${value}`]))
    return fetchData<ApplicableChecklist[]>(`/api/loans/checklists/applicable/?${new URLSearchParams([["kind", kind], ["include_all", `${includeAll}`], ...params])}`)
  },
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
const ERROR_CODES = ["entry_not_available", "entries_not_available", "entry_reserved", "reservation_closed", "reservation_not_due", "kit_item_not_available", "kit_empty", "entry_held", "entry_held_for_buyer", "checklist_incomplete", "checklist_changed", "checklist_exists", "loan_requests_disabled", "loan_requests_full", "loan_request_closed", "loan_request_all_or_nothing", "loan_request_not_bookable"]

type ErrorPayload = {
  code?: string
  params?: {
    available?: number
    // How many open requests a member can have.
    max?: number
    from?: string
    item?: string
    // The index is the place in the request.
    items?: { index: number; name: string; available: number }[]
    // One for each missing item of a kit.
    kits?: { index: number; name: string; item: string; available: number }[]
  }
}

const errorPayload = (reason: unknown) => reason instanceof ApiError ? reason.payload as ErrorPayload | null : null

/** What isn't free, if that is why several items and kits couldn't be booked together. */
function missingItems(reason: unknown): MissingItem[] {
  const { items = [], kits = [] } = errorPayload(reason)?.params ?? {}
  return [...items, ...kits.map(({ name, item, available }) => ({ name: `${name}: ${item}`, available }))]
}

/** Which of the chosen items of a request aren't free, by their place among all of them. */
export function notFreeOf(reason: unknown, chosen: Pick<ReservationRequestItem, "kit">[]) {
  const payload = errorPayload(reason)
  if (payload?.code !== "entries_not_available") return []
  const places = (ofKits: boolean) => chosen.flatMap((item, index) => (item.kit !== null) === ofKits ? [index] : [])
  const kits = new Map((payload.params?.kits ?? []).map(({ index }) => [index, { index: places(true)[index], available: 0 }]))
  return [...(payload.params?.items ?? []).map(({ index, available }) => ({ index: places(false)[index], available })), ...kits.values()]
}

/** What can still be booked without the items and kits that aren't free, or null if that isn't the reason or nothing is left. */
export function partialBooking<Row>(reason: unknown, items: Row[], kits: Row[] = []): { missing: MissingItem[]; rest: Row[] } | null {
  const payload = errorPayload(reason)
  if (payload?.code !== "entries_not_available") return null
  const without = (rows: Row[], missing: { index: number }[] = []) => rows.filter((_, index) => !missing.some((item) => item.index === index))
  const rest = [...without(items, payload.params?.items), ...without(kits, payload.params?.kits)]
  return rest.length > 0 ? { missing: missingItems(reason), rest } : null
}

export const quantityName = ({ entry_name, quantity }: Pick<ItemLine, "entry_name" | "quantity">) =>
  quantity > 1 ? `${entry_name} × ${quantity}` : entry_name

export function loanErrorMessage(t: TFunction, language: string, reason: unknown, fallbackKey: string) {
  const payload = errorPayload(reason)
  if (!payload?.code || !ERROR_CODES.includes(payload.code)) return t(fallbackKey)
  if ((payload.code === "entry_held" || payload.code === "entry_held_for_buyer") && payload.params?.available) {
    return t(`loans.errors.codes.${payload.code}_quantity`, { available: payload.params.available })
  }
  if (payload.code === "entry_not_available" && payload.params?.available) {
    return t("loans.errors.codes.entry_not_available_quantity", { available: payload.params.available })
  }
  const items = missingItems(reason).map(({ name, available }) => available > 0 ? `${name} (${t("loans.missing.some", { available })})` : name)
  return t(`loans.errors.codes.${payload.code}`, {
    item: payload.params?.item ?? "",
    available: payload.params?.available ?? 0,
    max: payload.params?.max ?? 0,
    items: new Intl.ListFormat(language).format(items),
    date: payload.params?.from ? formatDays(language, payload.params.from, payload.params.from) : "",
  })
}
