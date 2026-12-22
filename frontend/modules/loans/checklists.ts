import type { ChecklistAnswer, ChecklistItem, ApplicableChecklist, Checklist, ChecklistKind, LoanCheckState } from "./api"

/** One question in the dialog. The key survives a reload of the list, the id of the item doesn't. */
export type Question = { key: string; group: ApplicableChecklist; item: ChecklistItem }

export type Draft = { state: LoanCheckState; note: string }

export function questionsOf(groups: ApplicableChecklist[]): Question[] {
  return groups.flatMap((group) => {
    const seen = new Map<string, number>()
    return group.items.map((item) => {
      // Lists that are used together may contain the same text twice.
      const count = seen.get(item.text) ?? 0
      seen.set(item.text, count + 1)
      return { key: `${group.loan ?? group.entry}:${count}:${item.text}`, group, item }
    })
  })
}

export function answersOf(questions: Question[], drafts: Record<string, Draft>): ChecklistAnswer[] {
  return questions.map(({ key, group, item }) => ({
    entry: group.entry,
    loan: group.loan,
    item: item.id,
    state: drafts[key]?.state ?? "open",
    note: drafts[key]?.note.trim() ?? "",
  }))
}

/** The items a category's or entry's list adds with add_general: what would apply without it. */
export function generalItems(lists: Checklist[], kind: ChecklistKind, category: string | null): ChecklistItem[] {
  const ofCategory = category ? lists.find((list) => list.kind === kind && list.category === category) : undefined
  if (ofCategory && !ofCategory.add_general) return ofCategory.items
  const ofInventory = lists.find((list) => list.kind === kind && list.inventory !== null)
  return [...(ofInventory?.items ?? []), ...(ofCategory?.items ?? [])]
}
