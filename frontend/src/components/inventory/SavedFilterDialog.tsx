import { useEffect, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { InventoryModal } from "@/components/inventory/shared/inventory-modal"
import { Input } from "@/components/ui/input"
import { Switch } from "@/components/ui/switch"
import { useCan } from "@/hooks/use-can"
import { inventoryApi, type SavedFilter } from "@/utils/api/inventory"
import { SAVED_FILTERS_CHANGED_EVENT } from "@/utils/saved-filters"

type Props = { onClose: () => void } & (
  // Change the name of a filter and who sees it,
  | { saved: SavedFilter }
  // or store a search as a new one.
  | { saved?: undefined; inventory: string; inventoryName: string; query: string }
)

export function SavedFilterDialog(props: Props) {
  const { t } = useTranslation()
  const { saved, onClose } = props
  const inventory = saved ? saved.inventory : props.inventory
  const [name, setName] = useState(saved?.name ?? "")
  const [shared, setShared] = useState(saved?.is_shared ?? false)
  const [own, setOwn] = useState<SavedFilter[]>([])
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState("")
  useEffect(() => {
    let active = true
    // Without the list, the server still refuses a name that is taken.
    inventoryApi.listSavedFilters(inventory).then((all) => { if (active) setOwn(all.filter(({ is_own }) => is_own)) }, () => undefined)
    return () => { active = false }
  }, [inventory])
  // A filter that was shared before the role changed can only be changed once it isn't shared any more.
  const canShare = useCan("edit", inventory)
  const mustUnshare = shared && !canShare
  const replaced = saved ? undefined : own.find((other) => other.name === name.trim())

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!name.trim() || mustUnshare) return
    setSubmitting(true)
    setError("")
    try {
      const changes = { name: name.trim(), is_shared: shared }
      if (saved) await inventoryApi.updateSavedFilter(saved.uuid, changes)
      else if (replaced) await inventoryApi.updateSavedFilter(replaced.uuid, { ...changes, query: props.query })
      else await inventoryApi.createSavedFilter({ ...changes, inventory, query: props.query })
      window.dispatchEvent(new Event(SAVED_FILTERS_CHANGED_EVENT))
      onClose()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("search.saved.error"))
      setSubmitting(false)
    }
  }

  return (
    <InventoryModal title={t(saved ? "search.saved.edit" : "search.saved.title")} open submitting={submitting} onClose={onClose} onSubmit={save}>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <label className="grid gap-1.5 text-sm font-medium">
        {t("search.saved.name")}
        <Input autoFocus required maxLength={100} value={name} onChange={(event) => setName(event.target.value)} />
      </label>
      {replaced && <p role="status" className="text-sm text-muted-foreground">{t("search.saved.replaces")}</p>}
      {(canShare || saved?.is_shared) && <div className="grid gap-1 text-sm">
        <label className="flex cursor-pointer items-center justify-between gap-4 font-medium">
          {t("search.saved.shared")}
          <Switch checked={shared} onCheckedChange={setShared} aria-label={t("search.saved.shared")} />
        </label>
        <p role={mustUnshare ? "status" : undefined} className="text-muted-foreground">{t(mustUnshare ? "search.saved.mustUnshare" : "search.saved.sharedHint")}</p>
      </div>}
      {!saved && <p className="text-sm text-muted-foreground">{t("search.saved.place", { inventory: props.inventoryName })}</p>}
    </InventoryModal>
  )
}
