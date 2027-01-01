import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"
import { GlobeIcon } from "lucide-react"

import { PublicPhotoPicker } from "@/components/inventory/shared/public-photo-picker"
import { useCan } from "@/hooks/use-can"
import type { SlotProps } from "@/slots/slot-manager"

import { collectionErrorMessage, collectionsApi, type Collection } from "./api"
import { inTreeOrder, pathName } from "./tree"

/** The collections of the entry's inventory, with a checkbox each to put the entry in or take it out. */
export default function CollectionsCard({ entryUuid, entryType }: SlotProps["entry-details"]) {
  if (entryType !== "article" && entryType !== "box") return null
  // Entry pages stay mounted when navigating to another entry; a new card keeps one entry's state off the next.
  return <EntryCollectionsCard key={entryUuid} entryUuid={entryUuid} isArticle={entryType === "article"} />
}

function EntryCollectionsCard({ entryUuid, isArticle }: { entryUuid: string; isArticle: boolean }) {
  const { t } = useTranslation()
  const canEdit = useCan("edit")
  const [collections, setCollections] = useState<Collection[] | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState("")
  // Translated when shown, so a language change doesn't load the card again.
  const [loadError, setLoadError] = useState<unknown>(null)

  useEffect(() => {
    let active = true
    collectionsApi.forEntry(entryUuid).then((loaded) => {
      if (active) setCollections(loaded)
    }).catch((err: unknown) => {
      if (active) setLoadError(err)
    })
    return () => { active = false }
  }, [entryUuid])

  async function toggle(collection: Collection, include: boolean) {
    setBusy(collection.uuid)
    setError("")
    try {
      if (include) await collectionsApi.addEntries(collection.uuid, [entryUuid])
      else await collectionsApi.removeEntry(collection.uuid, entryUuid)
      // Taken out by hand, it can still be there by the rule.
      setCollections(await collectionsApi.forEntry(entryUuid))
    } catch (err) {
      setError(collectionErrorMessage(err, t, include ? "collections.errors.addEntry" : "collections.errors.removeEntry"))
    } finally {
      setBusy(null)
    }
  }

  if (collections === null) {
    return loadError !== null
      ? <p role="alert" className="text-sm text-destructive">{collectionErrorMessage(loadError, t, "collections.errors.load")}</p>
      : null
  }

  // The path only tells collections with the same name apart.
  const isAmbiguous = (name: string) => collections.filter((collection) => collection.name === name).length > 1

  // Whoever can't put it anywhere only sees where it is.
  const shown = canEdit ? collections : collections.filter((collection) => collection.has_entry)
  if (shown.length === 0 && !canEdit) return null

  return (
    <section className="grid gap-3 rounded-xl border bg-muted/15 p-4 sm:p-5" aria-labelledby={`collections-${entryUuid}`}>
      <h2 id={`collections-${entryUuid}`} className="text-sm font-semibold">{t("modules.collections.name")}</h2>
      {shown.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          {t("collections.card.none")}{" "}
          <Link to="/app/collections" className="text-primary underline-offset-4 hover:underline">{t("collections.card.create")}</Link>
        </p>
      ) : (
        <ul className="grid gap-2">
          {inTreeOrder(collections).filter(({ collection }) => shown.includes(collection)).map((node) => ({ ...node, label: isAmbiguous(node.collection.name) ? pathName(node) : node.collection.name })).map(({ collection, label }) => (
            <li key={collection.uuid} className="flex items-center justify-between gap-3 text-sm">
              <label className="flex items-center gap-2" title={collection.has_entry_by_rule ? t("collections.card.byRule") : collection.permissions.can_edit || !canEdit ? undefined : t("collections.card.readOnly")}>
                {canEdit && (
                  <input
                    type="checkbox"
                    checked={Boolean(collection.has_entry)}
                    disabled={busy !== null || !collection.permissions.can_edit || collection.has_entry_by_rule}
                    onChange={(event) => void toggle(collection, event.target.checked)}
                  />
                )}
                {label}
                {collection.has_entry_by_rule && <span className="text-xs text-muted-foreground">{t("collections.card.throughTag")}</span>}
                {collection.is_public && (
                  <span className="inline-flex items-center gap-1 text-xs text-muted-foreground" title={t("collections.public.addHint")}>
                    <GlobeIcon className="size-3.5" />{t("collections.public.badge")}
                  </span>
                )}
              </label>
              <Link to={`/app/collections/${collection.uuid}`} className="text-xs text-muted-foreground underline-offset-4 hover:underline">{t("collections.card.open")}</Link>
            </li>
          ))}
        </ul>
      )}
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {canEdit && isArticle && collections.some((collection) => collection.is_public && collection.has_entry) && <PublicPhotoPicker entryUuid={entryUuid} />}
    </section>
  )
}
