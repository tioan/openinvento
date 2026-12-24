import type { FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { InventoryModal } from "@/components/inventory/inventory-modal"

/** Asks whether the copy of an article gets its further photos too. */
export function DuplicatePhotosDialog({ name, open, onCancel, onConfirm }: {
  name: string
  open: boolean
  onCancel: () => void
  onConfirm: (photos: boolean) => void
}) {
  const { t } = useTranslation()

  function confirm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    onConfirm(new FormData(event.currentTarget).get("photos") === "with")
  }

  return (
    <InventoryModal
      title={t("articles.page.duplicatePhotos.title", { name })}
      open={open}
      submitLabel={t("articles.page.duplicate")}
      onClose={onCancel}
      onSubmit={confirm}
    >
      <p className="text-sm text-muted-foreground">{t("articles.page.duplicatePhotos.description")}</p>
      <fieldset className="grid gap-3">
        <legend className="sr-only">{t("articles.page.duplicatePhotos.description")}</legend>
        {(["without", "with"] as const).map((choice) => (
          <label key={choice} className="flex cursor-pointer gap-3 rounded-lg border p-3 has-checked:border-primary has-checked:bg-primary/5">
            <input autoFocus={choice === "without"} type="radio" name="photos" value={choice} defaultChecked={choice === "without"} className="mt-1" />
            <span>
              <span className="block font-medium">{t(`articles.page.duplicatePhotos.${choice}`)}</span>
              <span className="block text-sm text-muted-foreground">{t(`articles.page.duplicatePhotos.${choice}Hint`)}</span>
            </span>
          </label>
        ))}
      </fieldset>
    </InventoryModal>
  )
}
