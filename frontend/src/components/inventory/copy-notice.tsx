import { useState } from "react"
import { Trash2 } from "lucide-react"
import { useTranslation } from "react-i18next"
import { useLocation, useNavigate } from "react-router"
import { askConfirm } from "@/components/confirm/confirm"
import { Button } from "@/components/ui/button"
import { useCan } from "@/hooks/use-can"
import { inventoryApi, type InventoryEntry } from "@/utils/api/inventory"
import { ENTRY_PATHS } from "@/utils/entry-path"
import { deleteOrConfirm } from "@/utils/delete-in-use"

/** On the page of an area, shelf or box that was just created as a copy: says so, and lets people take it back. */
export function CopyNotice({ entry }: { entry: Pick<InventoryEntry, "uuid" | "name" | "type"> }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const canDelete = useCan("delete")
  const duplicatedFrom = (useLocation().state as { duplicatedFrom?: string } | null)?.duplicatedFrom
  const [deleting, setDeleting] = useState(false)
  const [error, setError] = useState("")
  if (!duplicatedFrom) return null

  async function remove() {
    if (!await askConfirm({
      title: t("duplicate.deleteCopyQuestion.title"),
      text: t("duplicate.deleteCopyQuestion.text", { name: entry.name }),
      action: t("articles.page.deleteCopy"),
      destructive: true,
    })) return
    setDeleting(true)
    setError("")
    try {
      const deleted = await deleteOrConfirm((confirmed) => (
        inventoryApi.remove(ENTRY_PATHS[entry.type], entry.uuid, { delete_contents: true, ...confirmed })
      ))
      if (!deleted) {
        setDeleting(false)
        return
      }
      navigate(`/app/${ENTRY_PATHS[entry.type]}/${duplicatedFrom}`, { replace: true })
      window.dispatchEvent(new Event("openinvento:inventory-moved"))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("areas.detail.errors.delete"))
      setDeleting(false)
    }
  }

  return (
    <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg bg-muted p-3 text-sm">
      <p role="status">{t("duplicate.notice")}</p>
      {canDelete && <Button variant="destructive" size="sm" disabled={deleting} onClick={() => void remove()}>
        <Trash2 />{t("articles.page.deleteCopy")}
      </Button>}
      {error && <p role="alert" className="basis-full text-destructive">{error}</p>}
    </div>
  )
}
