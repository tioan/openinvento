import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"
import { LibraryBigIcon, LockIcon, PlusIcon, XIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

import type { Collection, CollectionDetail } from "./api"
import { MAX_LEVELS, privateBelow } from "./tree"

type CollectionsBelowProps = {
  collection: CollectionDetail
  // All collections of the inventory.
  collections: Collection[]
  busy: boolean
  onTakeOut: (child: Collection) => void
  onCreate: (name: string) => void
}

/** The collections that are part of this one. Their entries show here as well. */
export default function CollectionsBelow({ collection, collections, busy, onTakeOut, onCreate }: CollectionsBelowProps) {
  const { t } = useTranslation()
  const [name, setName] = useState("")
  const children = collections.filter((child) => child.parent === collection.uuid)
  const canEdit = collection.permissions.can_edit
  const canCreate = canEdit && collection.path.length + 1 < MAX_LEVELS
  const unseen = collection.is_public ? privateBelow(collections, collection.uuid) : []

  if (children.length === 0 && !canCreate) return null

  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (name.trim()) onCreate(name.trim())
  }

  return (
    <section className="flex flex-col gap-3" data-testid="collections-below">
      <h2 className="text-lg font-semibold">{t("collections.below.title")}</h2>
      {children.length > 0 && (
        <ul className="overflow-hidden rounded-xl border">
          {children.map((child) => (
            <li key={child.uuid} className="flex items-center justify-between gap-4 border-b p-3 last:border-b-0">
              <Link to={`/app/collections/${child.uuid}`} className="flex min-w-0 items-center gap-3 hover:text-primary">
                <span className="flex size-10 shrink-0 items-center justify-center rounded-md bg-muted/40"><LibraryBigIcon className="size-4 text-muted-foreground" /></span>
                <span className="min-w-0">
                  <span className="block truncate font-medium">{child.name}</span>
                  <span className="flex items-center gap-2 text-sm text-muted-foreground">
                    {t("collections.entryCount", { count: child.entry_count })}
                    {collection.is_public && !child.is_public && <span className="inline-flex items-center gap-1"><LockIcon className="size-3.5" />{t("collections.below.private")}</span>}
                  </span>
                </span>
              </Link>
              {canEdit && (
                <Button
                  type="button" variant="ghost" size="icon" className="shrink-0" disabled={busy}
                  title={t("collections.below.takeOut", { name: child.name })} aria-label={t("collections.below.takeOut", { name: child.name })}
                  onClick={() => onTakeOut(child)}
                >
                  <XIcon />
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {unseen.length > 0 && (
        <p className="text-sm text-muted-foreground">{t("collections.below.privateHint", { names: unseen.map((child) => child.name).join(", ") })}</p>
      )}
      {canCreate && (
        <form className="flex flex-wrap items-center gap-2" onSubmit={create}>
          <Input className="min-w-0 flex-1 basis-56" value={name} maxLength={100} placeholder={t("collections.below.newName")} aria-label={t("collections.below.newName")} onChange={(event) => setName(event.target.value)} />
          <Button type="submit" variant="outline" disabled={busy || !name.trim()}><PlusIcon />{t("collections.below.create")}</Button>
        </form>
      )}
    </section>
  )
}
