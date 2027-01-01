import { useRef, useState } from "react"
import { useTranslation } from "react-i18next"

import { GonePiecesDialog } from "@/components/inventory/articles/gone-pieces-dialog"
import { useAccess } from "@/hooks/use-can"
import { inventoryApi, type CodeLookupMatch, type Piece } from "@/utils/api/inventory"
import { announceArticleQuantity } from "@/utils/article-quantity"
import { piecesInStock } from "@/utils/pieces"
import { isUnanswered, scanErrorMessage } from "@/utils/scan-actions"

export type ActionResult = {
  id: number
  text: string
  state: "done" | "undoing" | "undone" | "failed"
  /** Why undoing it didn't work. */
  error?: string
  undo?: () => Promise<unknown>
}

/** "cancelled" is the answer to a question about it. */
export type ActionOutcome = "done" | "cancelled" | { error: string }

type PiecesQuestion = { pieces: Piece[]; count: number; unrecorded: number; quantity: number; resolve: (gone: string[] | null) => void }

const MAX_RESULTS = 20

const announceMove = () => window.dispatchEvent(new Event("openinvento:inventory-moved"))

/** Takes, adds and moves entries, and keeps a list of what was done, with a way back. Render the dialog that it returns. */
export function useEntryActions() {
  const { t } = useTranslation()
  const can = useAccess()
  const nextId = useRef(0)
  const [results, setResults] = useState<ActionResult[]>([])
  const [question, setQuestion] = useState<PiecesQuestion | null>(null)

  function report(result: Omit<ActionResult, "id">) {
    const id = nextId.current++
    setResults((current) => [{ ...result, id }, ...current].slice(0, MAX_RESULTS))
  }

  async function sendStock(entry: CodeLookupMatch, change: number, pieces: { gone?: string[]; back?: string[] }) {
    const { quantity } = await inventoryApi.changeStock(entry.uuid, { change, ...pieces })
    announceArticleQuantity({ article: entry.uuid, quantity })
    return quantity
  }

  /** Which recorded pieces are gone. Null if the person changed their mind. */
  async function askForPieces(entry: CodeLookupMatch, count: number) {
    // The recorded pieces are for Editors. The server refuses others who would take one of them.
    if (!can("edit", entry.inventory.uuid)) return []
    const state = await inventoryApi.getPieces(entry.uuid)
    const recorded = piecesInStock(state)
    // The server refuses to take more than there is, so there is nothing to ask then.
    if (recorded.length === 0 || count > state.quantity) return []
    const scanned = recorded.find((piece) => piece.uuid === entry.serial_number?.piece)
    if (scanned && count === 1) return [scanned.uuid]
    const gone = await new Promise<string[] | null>((resolve) => setQuestion({
      pieces: recorded,
      count,
      unrecorded: Math.max(state.quantity - recorded.length, 0),
      quantity: state.quantity - count,
      resolve,
    }))
    setQuestion(null)
    return gone
  }

  async function failed(entry: CodeLookupMatch, reason: unknown): Promise<ActionOutcome> {
    if (isUnanswered(reason) && entry.type === "article") {
      // Trying again could take it twice, so say what is stored now.
      const state = await inventoryApi.getPieces(entry.uuid).catch(() => null)
      if (state) {
        announceArticleQuantity({ article: entry.uuid, quantity: state.quantity })
        return { error: t("scanActions.errors.noAnswerQuantity", { name: entry.name, quantity: state.quantity }) }
      }
    }
    return { error: scanErrorMessage(t, reason) }
  }

  /** Takes (a negative change) or adds pieces. back names the recorded piece that is there again. */
  async function changeStock(entry: CodeLookupMatch, change: number, back: string[] = []): Promise<ActionOutcome> {
    try {
      const gone = change < 0 ? await askForPieces(entry, -change) : []
      if (gone === null) return "cancelled"
      const quantity = await sendStock(entry, change, { gone, back })
      report({
        state: "done",
        text: t(change < 0 ? "scanActions.taken" : "scanActions.added", { amount: Math.abs(change), name: entry.name, quantity }),
        undo: () => sendStock(entry, -change, { gone: back, back: gone }),
      })
      return "done"
    } catch (reason) {
      return failed(entry, reason)
    }
  }

  async function move(entry: CodeLookupMatch, target: CodeLookupMatch): Promise<ActionOutcome> {
    try {
      const { previous_parent: previous } = await inventoryApi.moveEntry(entry.uuid, { parent: target.uuid })
      if (previous === target.uuid) {
        report({ state: "done", text: t("scanActions.alreadyThere", { name: entry.name, place: target.name }) })
        return "done"
      }
      announceMove()
      report({
        state: "done",
        text: t("scanActions.moved", { name: entry.name, place: target.name }),
        undo: async () => {
          await inventoryApi.moveEntry(entry.uuid, { parent: previous, expected_parent: target.uuid })
          announceMove()
        },
      })
      return "done"
    } catch (reason) {
      // Moving it again changes nothing if it is there already, so there is nothing to look up.
      return { error: scanErrorMessage(t, reason) }
    }
  }

  async function undo(result: ActionResult) {
    if (!result.undo) return
    const update = (changes: Partial<ActionResult>) =>
      setResults((current) => current.map((item) => item.id === result.id ? { ...item, ...changes } : item))
    update({ state: "undoing", error: undefined })
    try {
      await result.undo()
      update({ state: "undone", undo: undefined })
    } catch (reason) {
      // Without an answer it may have been undone. Undoing it again could change the stock twice.
      update({ state: "done", error: scanErrorMessage(t, reason), ...(isUnanswered(reason) && { undo: undefined }) })
    }
  }

  return {
    results,
    changeStock,
    move,
    undo,
    /** For what a module did. */
    reportDone: ({ text, undo }: Pick<ActionResult, "text" | "undo">) => report({ state: "done", text, undo }),
    reportFailure: (text: string) => report({ state: "failed", text }),
    dialog: question && (
      <GonePiecesDialog
        pieces={question.pieces}
        count={question.count}
        unrecorded={question.unrecorded}
        quantity={question.quantity}
        onCancel={() => question.resolve(null)}
        onConfirm={question.resolve}
      />
    ),
  }
}
