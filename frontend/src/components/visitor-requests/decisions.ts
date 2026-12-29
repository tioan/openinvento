import type { ReactNode } from "react"

/** One line of a request to borrow something, for the people who decide on it. */
export type DecidableItem = {
  id: number
  name: string
  quantity: number
  state: string
  can_accept: boolean
  // Pieces that are free on every day, next to the items before it, or null if it can't be accepted.
  free_pieces: number | null
  // Its first and last day, if they aren't the same for the whole request.
  days?: string
  // Shown after the name, to tell items of the same name apart.
  place?: ReactNode
}

/** Where the texts are that depend on who asks. */
export type RequestTexts = {
  // Has state, free, notFree, missing and the hints of the dialog.
  prefix: string
  answerLabel: string
  // Why an item that is gone can only be declined.
  notBookable: string
}

/** A chosen item that turned out not to be free, by its place among the chosen ones. */
export type NotFree = { index: number; available: number }

export const nameWithQuantity = ({ name, quantity }: Pick<DecidableItem, "name" | "quantity">) => quantity > 1 ? `${name} × ${quantity}` : name

export const isFree = (item: Pick<DecidableItem, "can_accept" | "free_pieces" | "quantity">) => item.can_accept && (item.free_pieces ?? 0) >= item.quantity

/** Whether anything of the request can be accepted now, or all of it if everything is needed together. */
export const canAccept = (items: Parameters<typeof isFree>[0][], needsEverything: boolean) => needsEverything ? items.every(isFree) : items.some(isFree)

/** The state to show for a whole request: "partly" if some of its items were declined. */
export function requestState<State extends string>({ state, items }: { state: State; items: { state: State }[] }) {
  const accepted = state === "accepted" || state === "lent"
  return accepted && items.some((item) => item.state === "declined") ? "partly" as const : state
}
