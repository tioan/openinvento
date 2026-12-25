import { useEffect, useState, type ComponentProps, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import type { ListActionRegistration } from "@/slots/slot-manager"

import { collectionErrorMessage, collectionsApi } from "./api"
import { inTreeOrder, pathName } from "./tree"

// The API takes this many entries at once.
const BATCH = 500

/** Puts the entries that somebody selected in a list into one of the collections of their inventory. */
export default function AddSelectedDialog({ entries, onClose }: ComponentProps<ListActionRegistration["component"]>) {
  const { t } = useTranslation()
  const [collections, setCollections] = useState<{ uuid: string; label: string }[] | null>(null)
  const [chosen, setChosen] = useState("")
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  // All entries of a list are in the same inventory.
  const firstEntry = entries[0]?.uuid

  useEffect(() => {
    if (!firstEntry) return
    let active = true
    collectionsApi.forEntry(firstEntry).then(
      (loaded) => {
        if (!active) return
        // With the names of those above, also if only the inner one can be edited.
        const nodes = inTreeOrder(loaded).filter(({ collection }) => collection.permissions.can_edit)
        setCollections(nodes.map((node) => ({ uuid: node.collection.uuid, label: pathName(node) })))
      },
      (reason: unknown) => { if (active) setError(collectionErrorMessage(reason, t, "collections.errors.load")) },
    )
    return () => { active = false }
  }, [firstEntry, t])

  async function add(event: FormEvent) {
    event.preventDefault()
    setSaving(true)
    setError("")
    try {
      const uuids = entries.map(({ uuid }) => uuid)
      for (let start = 0; start < uuids.length; start += BATCH) {
        await collectionsApi.addEntries(chosen, uuids.slice(start, start + BATCH))
      }
      onClose(true)
    } catch (reason) {
      setError(collectionErrorMessage(reason, t, "collections.addSelected.failed"))
      setSaving(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !saving) onClose(false) }}>
      <DialogContent>
        <form onSubmit={(event) => void add(event)} className="grid gap-4">
          <DialogHeader>
            <DialogTitle>{t("collections.addSelected.title")}</DialogTitle>
            <DialogDescription>{t("collections.addSelected.description", { count: entries.length })}</DialogDescription>
          </DialogHeader>
          {collections?.length === 0 && <p className="text-sm text-muted-foreground">
            {t("collections.addSelected.none")}{" "}
            <Link to="/app/collections" className="text-primary underline-offset-4 hover:underline">{t("collections.card.create")}</Link>
          </p>}
          {collections === null && !error && <p className="text-sm text-muted-foreground">{t("collections.loading")}</p>}
          {collections !== null && collections.length > 0 && <label className="grid gap-1.5 text-sm font-medium">
            {t("collections.addSelected.collection")}
            <select value={chosen} onChange={(event) => setChosen(event.target.value)} required disabled={saving} className="h-9 w-full rounded-lg border bg-background px-2 font-normal">
              <option value="" disabled>{t("collections.addSelected.choose")}</option>
              {collections.map(({ uuid, label }) => <option key={uuid} value={uuid}>{label}</option>)}
            </select>
          </label>}
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={saving} onClick={() => onClose(false)}>{t("collections.cancel")}</Button>
            <Button type="submit" disabled={saving || !chosen}>{t("collections.addEntry")}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
