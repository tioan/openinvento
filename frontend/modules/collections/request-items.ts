import type { KitContent, LoanRequestItem, RequestState } from "./api"
import { formatDays } from "./dates"

type Item = Pick<LoanRequestItem, "entry_name" | "quantity" | "starts_on" | "ends_on">

export const itemName = ({ entry_name, quantity }: Pick<Item, "entry_name" | "quantity">) =>
  quantity > 1 ? `${entry_name} × ${quantity}` : entry_name

/** What is in a kit, like "Camera, Battery × 2". */
export const kitContents = (language: string, items: KitContent[]) =>
  new Intl.ListFormat(language, { type: "unit" }).format(items.map(({ name, quantity }) => itemName({ entry_name: name, quantity })))

export const itemNames = (language: string, items: Item[]) => new Intl.ListFormat(language).format(items.map(itemName))

export const itemDays = (language: string, item: Item) => formatDays(language, item.starts_on, item.ends_on)

/** From the first day of all items to the last one. */
export function allDays(language: string, items: Item[]) {
  const first = items.map((item) => item.starts_on).sort()[0]
  const last = items.map((item) => item.ends_on).sort().at(-1) ?? first
  return formatDays(language, first, last)
}

/** The state to show for a whole request: "partly" if some of its items were declined. */
export function requestState<State extends RequestState>({ state, items }: { state: State; items: { state: State }[] }) {
  const accepted = state === "accepted" || state === "lent"
  return accepted && items.some((item) => item.state === "declined") ? "partly" as const : state
}
