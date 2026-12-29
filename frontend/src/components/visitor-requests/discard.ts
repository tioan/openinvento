import type { TFunction } from "i18next"

import { askConfirm } from "@/components/confirm/confirm"

import type { Contact } from "./contact"

/** A request that a visitor puts together: what is chosen, and what the visitor typed about themself. */
type Draft = Contact & { lines: unknown[] }

/** Whether throwing the request away loses more than one click: several items are chosen, or a contact field is filled. */
export const losesWork = ({ lines, name, email, contact, message }: Draft) =>
  lines.length > 1 || [name, email, contact, message].some((value) => value.trim() !== "")

/**
 * Asks before a request is thrown away if that loses work, for "Discard" on the page and "Cancel" in the form alike.
 * Resolves to whether to throw it away.
 */
export async function confirmDiscard(t: TFunction, draft: Draft) {
  if (!losesWork(draft)) return true
  return askConfirm({
    title: t("visitorRequests.discardQuestion.title"),
    text: t("visitorRequests.discardQuestion.text"),
    action: t("visitorRequests.discard"),
    destructive: true,
  })
}
