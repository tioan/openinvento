import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { InventoryModal } from "@/components/inventory/inventory-modal"
import { inventoryApi, type ContentsPdfOptions } from "@/utils/api/inventory"
import { openPdf } from "@/utils/open-pdf"

type PrintContentsDialogProps = {
  // The box, shelf or area to list, or null while the dialog is closed.
  container: { uuid: string; name: string } | null
  onClose: () => void
}

// The options for a printable list of what is in a box, shelf or area.
export function PrintContentsDialog({ container, onClose }: PrintContentsDialogProps) {
  const { t, i18n } = useTranslation()
  const [size, setSize] = useState<ContentsPdfOptions["size"]>("a4")
  const [firstLevelOnly, setFirstLevelOnly] = useState(false)
  const [generating, setGenerating] = useState(false)
  const [error, setError] = useState("")

  function close() {
    setError("")
    onClose()
  }

  async function print(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!container) return
    setGenerating(true)
    setError("")
    try {
      const pdf = await inventoryApi.generateContentsPdf(container.uuid, {
        size,
        first_level_only: firstLevelOnly,
        // Without the region: the server knows "de", not "de-DE".
        lang: (i18n.resolvedLanguage ?? "en").split("-")[0],
      })
      openPdf(pdf, "openinvento-contents.pdf")
      onClose()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("printContents.error"))
    } finally {
      setGenerating(false)
    }
  }

  return (
    <InventoryModal
      title={t("printContents.title", { name: container?.name ?? "" })}
      open={container !== null}
      submitting={generating}
      submitLabel={t("printContents.submit")}
      submittingLabel={t("printContents.generating")}
      onClose={close}
      onSubmit={print}
    >
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <p className="text-sm text-muted-foreground">{t("printContents.description")}</p>
      <label className="grid gap-1.5 text-sm font-medium">
        {t("manageCodes.paperSize")}
        <select
          value={size}
          onChange={(event) => setSize(event.target.value as ContentsPdfOptions["size"])}
          className="h-10 rounded-lg border bg-background px-3 font-normal"
        >
          <option value="a4">A4</option>
          <option value="a5">A5</option>
          <option value="letter">Letter</option>
        </select>
      </label>
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1" checked={firstLevelOnly} onChange={(event) => setFirstLevelOnly(event.target.checked)} />
        <span className="min-w-0">
          <span className="block font-medium">{t("printContents.firstLevelOnly")}</span>
          <span className="block text-xs text-muted-foreground">{t("printContents.firstLevelOnlyHint")}</span>
        </span>
      </label>
    </InventoryModal>
  )
}
