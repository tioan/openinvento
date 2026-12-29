import type { TFunction } from "i18next"

import { ApiError, deleteData, fetchData, patchData, postData } from "@/utils/api/base"
import type { CodeLabelOptions } from "@/utils/api/inventory"
import { isUnanswered } from "@/utils/scan-actions"

export type Problem = { code: string; params: { needed?: number; loaded?: number } }

export type Printer = { uuid: string; name: string; media: string; width_mm: number; last_error: string }
/** running is false if nothing gets printed, because the scheduler doesn't run. null: the server can't tell. */
export type Printers = { running: boolean | null; printers: Printer[] }

export type PrintJob = {
  uuid: string
  inventory: string | null
  printer: { uuid: string; name: string }
  origin: "person" | "test"
  // sent: the printer took everything. unclear: some labels may be missing. failed: nothing was printed.
  state: "queued" | "sending" | "sent" | "failed" | "unclear" | "cancelled"
  error: Problem | null
  count: number
  sent_count: number
  created_at: string
  created_by: { uuid: string; name: string; image: string | null } | null
  // What is on the first label.
  first: string
}
export type JobLabel = { entry: string; identifier: string; name: string }

export type PrintOrder = {
  printer: string
  inventory: string
  uuids: string[]
  copies: number
} & Pick<CodeLabelOptions, "layout" | "name" | "content" | "grouping" | "contents">

/** The free codes of a batch that was printed in advance. Each is printed once, so there are no copies. */
export type BatchOrder = {
  printer: string
  inventory: string
  batch: string
  /** Where the part before it ended. */
  after?: number
} & Pick<CodeLabelOptions, "layout" | "grouping">
/** next_after is where the next job starts, or null once all free codes are in a job. */
export type BatchJob = PrintJob & { next_after: number | null }

export type PrinterSetup = {
  uuid: string
  name: string
  host: string
  media: string
  half_cut: boolean
  enabled: boolean
  inventories: string[]
  last_success_at: string | null
  last_error: string
  tells_state: boolean | null
}
export type PrinterChanges = Partial<Pick<PrinterSetup, "name" | "host" | "media" | "half_cut" | "enabled" | "inventories">>
export type Administration = {
  running: boolean | null
  printers: PrinterSetup[]
  inventories: { uuid: string; name: string }[]
  media: { id: string; width_mm: number }[]
}
export type Look = { reachable: boolean; tells_state: boolean | null; width_mm: number | null; error: Problem | null }

const base = "/api/label-printers"
const administration = `${base}/administration/printers`

export const labelPrintersApi = {
  printers: (inventory: string) => fetchData<Printers>(`${base}/printers/?inventory=${encodeURIComponent(inventory)}`),
  jobs: (inventory: string) => fetchData<PrintJob[]>(`${base}/jobs/?inventory=${encodeURIComponent(inventory)}`),
  job: (uuid: string) => fetchData<PrintJob & { labels: JobLabel[] }>(`${base}/jobs/${uuid}/`),
  // The same uuid again prints nothing more, so a request without an answer can be repeated.
  print: (uuid: string, order: PrintOrder) => postData<PrintJob>(`${base}/jobs/`, { uuid, ...order }),
  printBatch: (uuid: string, order: BatchOrder) => postData<BatchJob>(`${base}/jobs/`, { uuid, ...order }),
  again: (uuid: string, job: string, labels?: number[]) => postData<PrintJob>(`${base}/jobs/${job}/again/`, { uuid, labels }),
  cancel: (job: string) => postData<PrintJob>(`${base}/jobs/${job}/cancel/`, {}),

  administration: () => fetchData<Administration>(`${administration}/`),
  create: (printer: PrinterChanges) => postData<PrinterSetup>(`${administration}/`, printer),
  update: (uuid: string, changes: PrinterChanges) => patchData<PrinterSetup>(`${administration}/${uuid}/`, changes),
  remove: (uuid: string) => deleteData<void>(`${administration}/${uuid}/`),
  look: (uuid: string) => postData<Look>(`${administration}/${uuid}/look/`, {}),
  test: (uuid: string, printer: string) => postData<PrintJob>(`${administration}/${printer}/test/`, { uuid }),
}

/** A random UUID. crypto.randomUUID() is missing on pages without HTTPS, which are common in home networks. */
export function newUuid(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 0x0f) | 0x40
  bytes[8] = (bytes[8] & 0x3f) | 0x80
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("")
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join("-")
}

const PROBLEMS = [
  "no_answer", "unknown_host", "address_refused", "no_tape", "tape_end", "wrong_label", "cover_open", "cutter", "power",
  "too_hot", "printer_error", "not_drawable", "interrupted", "stopped", "expired", "not_available", "codes_not_free",
]

/** What is wrong with the printer or the job, in one sentence. */
export function problemText(t: TFunction, { code, params }: Problem) {
  if (code === "wrong_label" && params.loaded) return t("labelPrinters.problems.wrong_width", params)
  return t(`labelPrinters.problems.${PROBLEMS.includes(code) ? code : "printer_error"}`)
}

const ERRORS = [
  "printing_not_running", "printer_queue_full", "printer_address_refused", "print_job_not_waiting", "print_job_running",
  "inaccessible_items", "label_not_printable",
]

/** Why a request failed. */
export function requestErrorText(t: TFunction, reason: unknown) {
  if (isUnanswered(reason)) return t("labelPrinters.errors.no_answer")
  const payload = reason instanceof ApiError ? reason.payload as { code?: string; params?: { characters?: string; parameter?: string } } | null : null
  const code = payload?.code ?? ""
  if (code === "label_name_unprintable") return t("manageCodes.errors.label_name_unprintable", { characters: payload?.params?.characters ?? "" })
  if (code === "invalid_parameter" && payload?.params?.parameter === "printer") return t("labelPrinters.errors.printer_gone")
  return t(`labelPrinters.errors.${ERRORS.includes(code) ? code : "failed"}`)
}
