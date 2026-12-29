import { pieceName } from "@/utils/pieces"

import type { Sale, SoldPiece } from "./api"

/** What is chosen for an article: its recorded pieces, and whether the others aren't recorded or not known. */
export type Choice = { pieces: string[]; others: boolean }

export const NO_CHOICE: Choice = { pieces: [], others: false }

export const isComplete = ({ pieces, others }: Choice, count: number) => pieces.length === count || (others && pieces.length < count)

/** The recorded pieces of a sale and their number: "SN-1, SN-2", or of a kit "Clamp: SN-1; Saw: SN-2". */
export function soldPieces(sale: Pick<Sale, "pieces" | "items">) {
  const names = (pieces: SoldPiece[]) => pieces.map(pieceName).join(", ")
  const items = sale.items.filter((item) => item.pieces.length > 0)
  return {
    count: items.reduce((sum, item) => sum + item.pieces.length, sale.pieces.length),
    pieces: sale.pieces.length > 0 ? names(sale.pieces) : items.map((item) => `${item.entry_name}: ${names(item.pieces)}`).join("; "),
  }
}
