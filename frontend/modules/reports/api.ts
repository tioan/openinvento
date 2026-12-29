import type { EntryType } from "@/slots/slot-manager"
import { fetchData } from "@/utils/api/base"

export const missingKinds = ["image", "category", "location", "label_code"] as const
export type MissingKind = (typeof missingKinds)[number]

/** For how many months an article can be unused (MONTHS in backend/modules/reports/unused.py). */
export const unusedMonths = [3, 6, 12, 24] as const
export type UnusedMonths = (typeof unusedMonths)[number]

export type ReportEntry = {
  uuid: string
  name: string
  type: EntryType
  icon: string | null
  image: string | null
  // Names of the places around the entry, from the outermost to the innermost.
  location: string[]
}
export type IncompleteEntry = ReportEntry & { missing: MissingKind[] }
export type UnusedEntry = ReportEntry & { last_used: string }
export type DuplicateGroup = { reason: "barcode" | "name"; code: string | null; entries: ReportEntry[] }
/** Once for each date of the entry. */
export type ExpiringEntry = ReportEntry & { date: string; field: { key: string; label: string } }

const report = <T>(name: string, inventory: string, more = "") =>
  fetchData<T[]>(`/api/reports/${name}/?inventory=${encodeURIComponent(inventory)}${more}`)

export const reportsApi = {
  incomplete: (inventory: string) => report<IncompleteEntry>("incomplete", inventory),
  unused: (inventory: string, months: UnusedMonths) => report<UnusedEntry>("unused", inventory, `&months=${months}`),
  duplicates: (inventory: string) => report<DuplicateGroup>("duplicates", inventory),
  expiring: (inventory: string) => report<ExpiringEntry>("expiring", inventory),
}
