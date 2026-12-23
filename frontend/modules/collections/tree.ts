import type { Collection } from "./api"

/** The most levels nested collections can have, the top one included. The backend checks it too. */
export const MAX_LEVELS = 5

export type TreeNode<T> = {
  collection: T
  // The collections above it, the top one first.
  above: T[]
}

type Nestable = Pick<Collection, "uuid" | "parent">

/** The collections with each one right after the one it is part of, otherwise in the order they came in. */
export function inTreeOrder<T extends Nestable>(collections: T[]): TreeNode<T>[] {
  const known = new Set(collections.map((collection) => collection.uuid))
  const ordered: TreeNode<T>[] = []
  const seen = new Set<string>()
  const visit = (collection: T, above: T[]) => {
    if (seen.has(collection.uuid)) return
    seen.add(collection.uuid)
    ordered.push({ collection, above })
    for (const child of collections) {
      if (child.parent === collection.uuid) visit(child, [...above, collection])
    }
  }
  for (const collection of collections) {
    if (!collection.parent || !known.has(collection.parent)) visit(collection, [])
  }
  // Only a loop in the data leaves some out.
  for (const collection of collections) visit(collection, [])
  return ordered
}

/** All collections below this one. */
export function descendantsOf<T extends Nestable>(collections: T[], uuid: string): T[] {
  return inTreeOrder(collections)
    .filter((node) => node.above.some((collection) => collection.uuid === uuid))
    .map((node) => node.collection)
}

/** The private collections that end a branch for visitors: they see nothing from these or from what is below. */
export function privateBelow(collections: Collection[], uuid: string): Collection[] {
  return collections
    .filter((collection) => collection.parent === uuid && collection.uuid !== uuid)
    .flatMap((child) => (child.is_public ? privateBelow(collections.filter((item) => item.uuid !== uuid), child.uuid) : [child]))
}

/** The names with those of the collections above, for lists and selects: "Tools › Saws". */
export const pathName = (node: TreeNode<Pick<Collection, "uuid" | "parent" | "name">>) =>
  [...node.above, node.collection].map((collection) => collection.name).join(" › ")
