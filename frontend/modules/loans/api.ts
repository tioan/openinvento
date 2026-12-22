import type { TFunction } from "i18next"

import { ApiError, fetchData, patchData, postData } from "@/utils/api/base"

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
}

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

export type LoanSettings = { show_names: boolean }

export const loansApi = {
  list: () => fetchData<Loan[]>("/api/loans/"),
  create: (payload: {
    entry: string
    quantity: number
    due_at: string | null
    notes: string
  }) => postData<Loan>("/api/loans/", payload),
  return: (id: number) => postData<Loan>(`/api/loans/${id}/return/`),
  listReservations: (inventory: string) =>
    fetchData<Reservation[]>(`/api/loans/reservations/?inventory=${encodeURIComponent(inventory)}`),
  reserve: (payload: Pick<Reservation, "entry" | "quantity" | "starts_on" | "ends_on" | "notes">) =>
    postData<Reservation>("/api/loans/reservations/", payload),
  cancelReservation: (id: number) => postData<void>(`/api/loans/reservations/${id}/cancel/`),
  lendReservation: (id: number) => postData<Loan>(`/api/loans/reservations/${id}/lend/`),
  getSettings: (inventory: string) => fetchData<LoanSettings>(`/api/loans/settings/${inventory}/`),
  updateSettings: (inventory: string, settings: Partial<LoanSettings>) =>
    patchData<LoanSettings>(`/api/loans/settings/${inventory}/`, settings),
}

// The server answers in English with a code; these are translated, everything else gets the fallback text.
const ERROR_CODES = ["entry_not_available", "entry_reserved", "reservation_closed", "reservation_not_due"]

export function loanErrorMessage(t: TFunction, language: string, reason: unknown, fallbackKey: string) {
  const payload = reason instanceof ApiError ? reason.payload as { code?: string; params?: { available?: number; from?: string } } : null
  if (!payload?.code || !ERROR_CODES.includes(payload.code)) return t(fallbackKey)
  if (payload.code === "entry_not_available" && payload.params?.available) {
    return t("loans.errors.codes.entry_not_available_quantity", { available: payload.params.available })
  }
  return t(`loans.errors.codes.${payload.code}`, {
    date: payload.params?.from ? formatDays(language, payload.params.from, payload.params.from) : "",
  })
}
