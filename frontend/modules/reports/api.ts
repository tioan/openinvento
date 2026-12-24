import { fetchData } from "@/utils/api/base"

export const missingKinds = ["image", "category", "location"] as const
export type MissingKind = (typeof missingKinds)[number]

export type IncompleteEntry = {
  uuid: string
  name: string
  type: "article" | "box"
  icon: string | null
  image: string | null
  // Names of the places around the entry, from the outermost to the innermost.
  location: string[]
  missing: MissingKind[]
}

export const reportsApi = {
  incomplete: (inventory: string) =>
    fetchData<IncompleteEntry[]>(`/api/reports/incomplete/?inventory=${encodeURIComponent(inventory)}`),
}
