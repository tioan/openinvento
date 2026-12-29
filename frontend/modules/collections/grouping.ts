/** Identical entries of a public collection, shown once with a list of each, see dev-docs/public-identical-entries.md. */

type GroupOf<Item> = (item: Item) => string | null | undefined

/** The items with identical ones put together, each group at the place of its first. Without a group, one is alone. */
export function gather<Item>(items: Item[], groupOf: GroupOf<Item>): Item[][] {
  const groups = new Map<string, Item[]>()
  const gathered: Item[][] = []
  for (const item of items) {
    const key = groupOf(item)
    const found = key ? groups.get(key) : undefined
    if (found) {
      found.push(item)
      continue
    }
    const group = [item]
    gathered.push(group)
    if (key) groups.set(key, group)
  }
  return gathered
}

/** The note that all of the items have, or null if they differ: then each one shows its own. */
export const sharedNote = (items: { note: string }[]) => items.every(({ note }) => note === items[0].note) ? items[0]?.note ?? "" : null

/** How many pieces the items are together. One entry can be several; a kit or an unknown quantity counts as one. */
export const piecesOf = (items: { quantity?: number | null }[]) => items.reduce((sum, { quantity }) => sum + (quantity ?? 1), 0)

type Order<Item> = { group: GroupOf<Item>; room: (item: Item) => string; code: (item: Item) => string }

/** The pieces of each group next to each other: room by room, those without a room last, then by identifier. */
export function arrange<Item>(items: Item[], language: string, { group, room, code }: Order<Item>): Item[] {
  const { compare } = new Intl.Collator(language, { numeric: true })
  const byPlace = (one: Item, other: Item) =>
    Number(!room(one)) - Number(!room(other)) || compare(room(one), room(other)) || compare(code(one), code(other))
  return gather(items, group).flatMap((pieces) => pieces.sort(byPlace))
}
