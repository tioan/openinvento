import { ImageIcon } from "lucide-react"

import { getApiUrl } from "@/utils/api/base"

import type { PublicCollectionEntry } from "./api"

/** One entry on the public page of a collection. */
export default function PublicEntryCard({ entry }: { entry: PublicCollectionEntry }) {
  return (
    <li className="overflow-hidden rounded-xl border bg-card text-card-foreground">
      {entry.image ? (
        <img src={getApiUrl(entry.image)} alt="" loading="lazy" className="aspect-square w-full object-cover" />
      ) : (
        <div className="flex aspect-square w-full items-center justify-center bg-muted/40"><ImageIcon className="size-8 text-muted-foreground" /></div>
      )}
      <div className="grid gap-1 p-3">
        <p className="font-medium break-words">{entry.name}</p>
      </div>
    </li>
  )
}
