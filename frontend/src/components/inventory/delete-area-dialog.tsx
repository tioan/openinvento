import { useEffect, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { InventoryModal } from "@/components/inventory/shared/inventory-modal"
import { inventoryApi, type Area } from "@/utils/api/inventory"
import { getAreaContents } from "@/utils/areas"
import { deleteOrConfirm } from "@/utils/delete-in-use"

/**
 * Shows how much is inside an area and asks whether that is deleted with it or moves to its parent. Closed while area
 * is null. onDeleted gets the parent the area was in. What is still lent out or reserved is named and confirmed again.
 */
export function DeleteAreaDialog({ area, onClose, onDeleted }: {
  area: Pick<Area, "uuid" | "name"> | null
  onClose: () => void
  onDeleted: (parent: string | null) => Promise<void> | void
}) {
  const { t } = useTranslation()
  const [loaded, setLoaded] = useState<{ area: string; contents: ReturnType<typeof getAreaContents> } | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [error, setError] = useState("")
  const uuid = area?.uuid
  const contents = loaded && loaded.area === uuid ? loaded.contents : null

  useEffect(() => {
    if (!uuid) return
    let active = true
    void inventoryApi.listEntries({ within: uuid }).then((entries) => {
      if (active) setLoaded({ area: uuid, contents: getAreaContents(uuid, entries) })
    }, (reason: unknown) => {
      if (active) setError(reason instanceof Error ? reason.message : t("areas.detail.errors.load"))
    })
    return () => { active = false }
  }, [uuid, t])

  function close() {
    setError("")
    // Counted again the next time.
    setLoaded(null)
    onClose()
  }

  async function deleteArea(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!area || !contents) return
    // Without the choice there is nothing to keep, or it can't be kept.
    const keep = new FormData(event.currentTarget).get("delete-contents") === "keep"
    setDeleting(true)
    setError("")
    try {
      const deleted = await deleteOrConfirm((confirmed) => (
        inventoryApi.remove("areas", area.uuid, { delete_contents: !keep, ...confirmed })
      ))
      if (!deleted) return
      close()
      await onDeleted(contents.parent)
      window.dispatchEvent(new Event("openinvento:inventory-moved"))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("areas.errors.delete"))
    } finally {
      setDeleting(false)
    }
  }

  const summary = contents && [
    ...(contents.areas > 0 ? [t("areas.detail.summarySubAreas", { count: contents.areas })] : []),
    ...(contents.shelves > 0 ? [t("areas.detail.summaryShelves", { count: contents.shelves })] : []),
    ...(contents.boxes > 0 ? [t("areas.detail.summaryBoxes", { count: contents.boxes })] : []),
    ...(contents.articles > 0 ? [t("areas.detail.summaryArticles", { count: contents.articles })] : []),
  ].join(" · ")

  return (
    <InventoryModal
      title={area ? t("areas.deleteDialog.title", { name: area.name }) : ""}
      open={area !== null}
      submitting={deleting}
      submitDisabled={!contents}
      submitLabel={t("areas.deleteDialog.submit")}
      submittingLabel={t("areas.detail.deleting")}
      destructive
      onClose={close}
      onSubmit={deleteArea}
    >
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {area && !contents && !error && <p className="text-sm text-muted-foreground">{t("areas.detail.loading")}</p>}
      {contents?.total === 0 && <p className="text-sm text-muted-foreground">{t("areas.deleteDialog.empty")}</p>}
      {contents && contents.total > 0 && <>
        <p className="text-sm">{t("areas.deleteDialog.contains", { contents: summary })}</p>
        {!contents.canKeep ? (
          <p className="text-sm text-muted-foreground">{t("areas.deleteDialog.cannotKeep")}</p>
        ) : (
          <fieldset className="grid gap-3">
            <legend className="sr-only">{t("areas.deleteDialog.choice")}</legend>
            <label className="flex cursor-pointer gap-3 rounded-lg border p-3 has-checked:border-primary has-checked:bg-primary/5">
              <input autoFocus type="radio" name="delete-contents" value="keep" defaultChecked className="mt-1" />
              <span>
                <span className="block font-medium">{t("areas.deleteDialog.keepContents")}</span>
                <span className="block text-sm text-muted-foreground">
                  {contents.parent ? t("areas.deleteDialog.keepInParentDescription") : t("areas.deleteDialog.keepAtTopDescription")}
                </span>
              </span>
            </label>
            <label className="flex cursor-pointer gap-3 rounded-lg border p-3 has-checked:border-destructive has-checked:bg-destructive/5">
              <input type="radio" name="delete-contents" value="with" className="mt-1" />
              <span>
                <span className="block font-medium">{t("areas.deleteDialog.withContents")}</span>
                <span className="block text-sm text-muted-foreground">{t("areas.deleteDialog.withContentsDescription")}</span>
              </span>
            </label>
          </fieldset>
        )}
      </>}
    </InventoryModal>
  )
}
