import { EMPTY_CONTACT, type Contact } from "@/components/visitor-requests/contact"

import type { PublicArticle, PublicKit } from "./api"

// How many articles and kits the backend takes in one request, see purchase_requests.py.
export const MAX_ITEMS = 20

/** An article or kit a visitor asks for. An empty amount means the asking price. */
export type DraftLine = { item: PublicArticle | PublicKit; quantity: string; amount: string }

/** A request that a visitor puts together. The page keeps it while more is chosen, and nothing stores it. */
export type PurchaseDraft = Contact & { lines: DraftLine[]; needsEverything: boolean }

export const EMPTY_DRAFT: PurchaseDraft = { ...EMPTY_CONTACT, lines: [], needsEverything: false }

export const withItem = (draft: PurchaseDraft, item: DraftLine["item"]): PurchaseDraft =>
  ({ ...draft, lines: [...draft.lines, { item, quantity: "1", amount: "" }] })

export const withoutItem = (draft: PurchaseDraft, id: string): PurchaseDraft =>
  ({ ...draft, lines: draft.lines.filter((line) => line.item.id !== id) })
