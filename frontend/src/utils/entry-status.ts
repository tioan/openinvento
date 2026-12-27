/** What became of an entry (backend/inventory/lifecycle.py). */
export const ENTRY_STATUSES = ["active", "broken", "lost", "sold", "given_away", "disposed"] as const
export type EntryStatus = (typeof ENTRY_STATUSES)[number]

/** With one of the other statuses an entry is archived: it's hidden unless somebody asks for it. */
export const isArchivedStatus = (status: EntryStatus) => status !== "active" && status !== "broken"

/** Today where the user is, as the API and date fields write it. */
export function today() {
  const now = new Date()
  return [now.getFullYear(), now.getMonth() + 1, now.getDate()].map((part) => String(part).padStart(2, "0")).join("-")
}

/** A date without a time, which would be the day before in some time zones if it were read as one. */
export const dayText = (day: string, language: string) => new Date(`${day}T00:00`).toLocaleDateString(language, { dateStyle: "medium" })
