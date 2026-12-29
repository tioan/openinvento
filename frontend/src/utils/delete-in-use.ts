import { askConfirm } from "@/components/confirm/confirm"
import i18n from "@/i18n"
import { ApiError, getErrorCode } from "@/utils/api/base"

type Use = "lent" | "reserved" | "problem" | "held"
/** What is still in use, from the server (backend/inventory/deleting.py). It names 20 entries at most, count is all of them. */
export type EntryUses = Partial<Record<Use, { count: number; entries: { uuid: string; name: string }[] }>>

const USES: Use[] = ["lent", "reserved", "problem", "held"]

function useLine(use: Use, names: string) {
  if (use === "lent") return i18n.t("deleteInUse.lent", { names })
  if (use === "reserved") return i18n.t("deleteInUse.reserved", { names })
  if (use === "problem") return i18n.t("deleteInUse.problem", { names })
  return i18n.t("deleteInUse.held", { names })
}

/** One line for each use, with the names of the entries. */
export function entryUseLines(uses: EntryUses) {
  return USES.flatMap((use) => {
    const found = uses[use]
    if (!found) return []
    const names = found.entries.map(({ name }) => name).join(", ")
    const more = found.count - found.entries.length
    return [useLine(use, more > 0 ? i18n.t("deleteInUse.andMore", { names, number: more }) : names)]
  })
}

/** What is still in use, if that is why the server deleted nothing. */
export function getEntryUses(reason: unknown): EntryUses | null {
  if (getErrorCode(reason) !== "entries_in_use") return null
  return ((reason as ApiError).payload as { params?: { uses?: EntryUses } }).params?.uses ?? {}
}

/**
 * Deletes something. If it is still in use, the user sees the names and has to confirm that too.
 * Returns whether it was deleted.
 */
export async function deleteOrConfirm(remove: (confirmed?: { include_busy: true }) => Promise<unknown>) {
  try {
    await remove()
  } catch (reason) {
    const uses = getEntryUses(reason)
    if (!uses) throw reason
    if (!await askConfirm({
      title: i18n.t("deleteInUse.question.title"),
      text: i18n.t("deleteInUse.title"),
      items: entryUseLines(uses),
      note: i18n.t("deleteInUse.question.note"),
      action: i18n.t("actions.delete"),
      destructive: true,
    })) return false
    await remove({ include_busy: true })
  }
  return true
}
