import type { TFunction } from "i18next"

import { ApiError } from "@/utils/api/base"
import type { Piece, PiecesState } from "@/utils/api/inventory"

/** The category field that holds the serial number of an article without pieces. */
export const SERIAL_NUMBER_KEY = "serial_number"

// The error codes of pieces that have a translation. Other errors show the server's English text.
const ERROR_CODES = [
  "more_pieces_than_stock",
  "piece_already_gone",
  "piece_already_in_stock",
  "piece_incomplete",
  "piece_not_found",
  "serial_number_exists",
  "serial_number_in_pieces",
  "serial_number_too_long",
]

/** The code and the parameters of an error of the API, or nothing for any other error. */
export function pieceError(reason: unknown): { code?: string; params?: Record<string, unknown> } {
  return reason instanceof ApiError && reason.payload && typeof reason.payload === "object" ? reason.payload : {}
}

export function pieceErrorMessage(t: TFunction, reason: unknown, fallback: string) {
  const { code } = pieceError(reason)
  if (code && ERROR_CODES.includes(code)) return t(`articles.pieces.errors.${code}`)
  return reason instanceof Error ? reason.message : fallback
}

export const piecesInStock = (state: PiecesState) => state.pieces.filter((piece) => piece.gone_at === null)

/** What a piece is called: its serial number, or its note without one. */
export const pieceName = (piece: Pick<Piece, "serial_number" | "note">) => piece.serial_number || piece.note
