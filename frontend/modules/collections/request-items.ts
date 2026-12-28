import type { KitContent, LoanRequestItem, LoanRequestStatus } from "./api"
import { formatDays } from "./dates"

type Item = Pick<LoanRequestItem, "entry_name" | "quantity" | "starts_on" | "ends_on">

/** The name of an entry or kit on the public page, with its identifier where identical ones have to be told apart. */
export const labelled = ({ name, identifier }: { name: string; identifier?: string | null }) =>
  identifier ? `${name} (${identifier})` : name

export const itemName = ({ entry_name, quantity }: Pick<Item, "entry_name" | "quantity">) =>
  quantity > 1 ? `${entry_name} × ${quantity}` : entry_name

/** What is in a kit, like "Camera, Battery × 2". */
export const kitContents = (language: string, items: KitContent[]) =>
  new Intl.ListFormat(language, { type: "unit" }).format(items.map(({ name, quantity }) => itemName({ entry_name: name, quantity })))

/** The name of an item of the visitor's own request, with which one it is as far as the public page says so. */
export function statusItemName(item: LoanRequestStatus["items"][number]) {
  const which = [item.identifier, item.room.join(" › ")].filter(Boolean).join(" · ")
  return which ? `${itemName(item)} (${which})` : itemName(item)
}

export const itemDays = (language: string, item: Item) => formatDays(language, item.starts_on, item.ends_on)

/** From the first day of all items to the last one. */
export function allDays(language: string, items: Item[]) {
  const first = items.map((item) => item.starts_on).sort()[0]
  const last = items.map((item) => item.ends_on).sort().at(-1) ?? first
  return formatDays(language, first, last)
}
