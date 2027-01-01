import { useEffect, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { InventoryModal } from "@/components/inventory/shared/inventory-modal"
import { useLabelPrinterOptions } from "@/hooks/use-label-printer-options"
import Slot from "@/slots/Slot"
import { inventoryApi, type CodeLabelOptions, type ContentsPdfOptions, type LabelMedia } from "@/utils/api/inventory"
import { codeErrorMessage } from "@/utils/code-errors"
import { hasFixedSize, labelMediaName } from "@/utils/label-media"
import { openPdf } from "@/utils/open-pdf"

type PrintContentsDialogProps = {
  // The box, shelf or area to list, or null while the dialog is closed.
  container: { uuid: string; name: string; inventory: string } | null
  onClose: () => void
}

type TapeOptions = Omit<CodeLabelOptions, "uuids">

// The options for a printable list of what is in a box, shelf or area: on paper, or in short on label tape.
export function PrintContentsDialog({ container, onClose }: PrintContentsDialogProps) {
  const { t, i18n } = useTranslation()
  const labelOptions = useLabelPrinterOptions(container !== null)
  const [output, setOutput] = useState<"paper" | "tape">("paper")
  const [size, setSize] = useState<ContentsPdfOptions["size"]>("a4")
  const [firstLevelOnly, setFirstLevelOnly] = useState(false)
  const [images, setImages] = useState(false)
  const [mediaId, setMediaId] = useState("")
  const [printName, setPrintName] = useState(true)
  // The label size of the printer that is chosen in the slot below. It wins over the choice here.
  const [printerMediaId, setPrinterMediaId] = useState<string | null>(null)
  const [generating, setGenerating] = useState(false)
  const [error, setError] = useState("")

  const printerMedia = labelOptions?.media.find((media) => media.id === printerMediaId)
  const media = printerMedia ?? labelOptions?.media.find((media) => media.id === (mediaId || labelOptions.default_media)) ?? labelOptions?.media[0]
  // The first layout is the one that suits the tape best.
  const label: TapeOptions | null = output === "tape" && media
    ? { media: media.id, layout: media.layouts[0], name: printName, content: "label_code", contents: true }
    : null

  function close() {
    setError("")
    onClose()
  }

  async function create(uuid: string) {
    if (label) {
      const url = URL.createObjectURL(await inventoryApi.generateLabelPrinterLabels({ ...label, uuids: [uuid] }))
      const link = document.createElement("a")
      link.href = url
      link.download = "openinvento-contents.png"
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
      return
    }
    const pdf = await inventoryApi.generateContentsPdf(uuid, {
      size,
      first_level_only: firstLevelOnly,
      images,
      // Without the region: the server knows "de", not "de-DE".
      lang: (i18n.resolvedLanguage ?? "en").split("-")[0],
    })
    openPdf(pdf, "openinvento-contents.pdf")
  }

  async function print(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!container) return
    setGenerating(true)
    setError("")
    try {
      await create(container.uuid)
      onClose()
    } catch (reason) {
      setError(label ? codeErrorMessage(t, reason, t("manageCodes.errors.label")) : reason instanceof Error ? reason.message : t("printContents.error"))
    } finally {
      setGenerating(false)
    }
  }

  return (
    <InventoryModal
      title={t("printContents.title", { name: container?.name ?? "" })}
      open={container !== null}
      submitting={generating}
      submitLabel={t(label ? "printContents.downloadLabel" : "printContents.submit")}
      submittingLabel={t("printContents.generating")}
      onClose={close}
      onSubmit={print}
    >
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <label className="grid gap-1.5 text-sm font-medium">
        {t("manageCodes.output")}
        <select
          value={label ? "tape" : "paper"}
          onChange={(event) => setOutput(event.target.value as typeof output)}
          className="h-10 w-full min-w-0 rounded-lg border bg-background px-3 font-normal"
        >
          <option value="paper">{t("printContents.outputs.paper")}</option>
          {/* Labels need the tapes from the server; without them only the PDF is offered. */}
          {labelOptions && <option value="tape">{t("printContents.outputs.tape")}</option>}
        </select>
      </label>
      <p className="text-sm text-muted-foreground">{t(label ? "printContents.tapeDescription" : "printContents.description")}</p>
      {!label && <>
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
        <CheckboxField checked={firstLevelOnly} onChange={setFirstLevelOnly} label={t("printContents.firstLevelOnly")} hint={t("printContents.firstLevelOnlyHint")} />
        <CheckboxField checked={images} onChange={setImages} label={t("printContents.images")} hint={t("printContents.imagesHint")} />
      </>}
      {label && media && container && <>
        {!printerMedia && (
          <label className="grid gap-1.5 text-sm font-medium">
            {t("manageCodes.labelMediaTape")}
            <select value={media.id} onChange={(event) => setMediaId(event.target.value)} className="h-10 w-full min-w-0 rounded-lg border bg-background px-3 font-normal">
              {/* The names of what is inside make tape longer. A label with a fixed size has no room for them. */}
              {labelOptions?.media.filter((option) => !hasFixedSize(option)).map((option) => <option key={option.id} value={option.id}>{labelMediaName(t, option)}</option>)}
            </select>
          </label>
        )}
        <CheckboxField checked={printName} onChange={setPrintName} label={t("manageCodes.printName")} hint={t("manageCodes.printNameHint")} />
        <LabelPreview uuid={container.uuid} media={media} name={printName} />
        <Slot
          name="more-print-actions"
          entryUuids={[container.uuid]}
          inventoryUuid={container.inventory}
          options={{ layout: label.layout, name: label.name, content: label.content, contents: true }}
          onMediaChange={setPrinterMediaId}
        />
      </>}
    </InventoryModal>
  )
}

function CheckboxField({ checked, onChange, label, hint }: { checked: boolean; onChange: (checked: boolean) => void; label: string; hint: string }) {
  return (
    <label className="flex items-start gap-2 text-sm">
      <input type="checkbox" className="mt-1" checked={checked} onChange={(event) => onChange(event.target.checked)} />
      <span className="min-w-0">
        <span className="block font-medium">{label}</span>
        <span className="block text-xs text-muted-foreground">{hint}</span>
      </span>
    </label>
  )
}

// The label as it will come out. Without a label code yet, it shows a sample code of the same length.
function LabelPreview({ uuid, media, name }: { uuid: string; media: LabelMedia; name: boolean }) {
  const { t } = useTranslation()
  const [preview, setPreview] = useState<{ url: string; length: number; level: string } | null>(null)
  useEffect(() => {
    let active = true
    let url = ""
    void (async () => {
      const { image, errorCorrection } = await inventoryApi.generateLabelPrinterPreview({
        uuid, media: media.id, layout: media.layouts[0], name, content: "label_code", contents: true, preview: true,
      })
      const { width } = await createImageBitmap(image)
      if (!active) return
      url = URL.createObjectURL(image)
      setPreview({ url, length: Math.round(width / media.dpi * 25.4), level: errorCorrection })
    })().catch(() => {
      // Only a preview. What is wrong with the label is said when it is downloaded.
      if (active) setPreview(null)
    })
    return () => { active = false; if (url) URL.revokeObjectURL(url) }
  }, [uuid, media, name])
  if (!preview) return null
  return (
    <div className="grid min-w-0 gap-1.5">
      {/* The label can be longer than the dialog is wide, so it scrolls on its own. */}
      <span className="block w-fit max-w-full overflow-x-auto rounded-sm border bg-white px-1 py-1.5">
        <img src={preview.url} alt={t("printContents.preview")} style={{ height: `${Math.max(media.width_mm * 3, 48)}px` }} className="block w-auto max-w-none" />
      </span>
      <p className="text-xs text-muted-foreground">{t("manageCodes.labelDetails", { length: preview.length, level: preview.level })}</p>
    </div>
  )
}
