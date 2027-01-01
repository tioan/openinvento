import { useEffect, useMemo, useRef, useState, type ChangeEvent, type FormEvent, type ReactNode } from "react"
import { ArrowLeft, TagsIcon } from "lucide-react"
import { Link, useNavigate, useParams, useSearchParams } from "react-router"
import { useTranslation } from "react-i18next"
import BaseScreen from "@/layouts/BaseScreen"
import { ArticleIconPicker } from "@/components/inventory/articles/article-icon-picker"
import { ImageUploadField } from "@/components/inventory/articles/image-upload-field"
import { BarcodeListField } from "@/components/inventory/articles/barcode-list-field"
import { CategoryFields } from "@/components/inventory/categories/category-fields"
import { ArticleLocationPicker } from "@/components/inventory/articles/article-location-picker"
import { SearchableOptionPicker } from "@/components/inventory/shared/searchable-option-picker"
import { NewLabelNotice } from "@/components/inventory/codes/new-label-notice"
import { TemplatePicker } from "@/components/inventory/shared/template-picker"
import { barcodesPayload, type BarcodeDraft } from "@/utils/barcodes"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { getSelectedInventoryUuid, inventoryApi, type Area, type Article, type ArticleCategory, type CategoryField, type Box, type EntryTemplate, type Shelf } from "@/utils/api/inventory"
import { getMediaUrl } from "@/utils/api/base"
import { useEntryTemplates } from "@/hooks/use-entry-templates"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import { fieldInputName, reminderInputName } from "@/utils/field-values"
import { getCategoryLabel } from "@/utils/i18n-labels"
import { compressArticleImage } from "@/utils/article-image"
import { SaveBar } from "@/components/inventory/shared/save-bar"
import { TagSelector } from "@/components/inventory/categories/tag-selector"
import { getAreaOptions } from "@/utils/areas"
import { assignedState, assignLabelPath, createWithLabel, labelErrorMessage, readSeries } from "@/utils/label-assignment"
import { formatLabelCode } from "@/utils/label-code"
import AIQuickCreation from "../../../modules/ai_assistant/AIQuickCreation"
import type { AIQuickCreationResult } from "../../../modules/ai_assistant/api"

// What the form starts with, besides the values of the fields.
const EMPTY = { name: "", description: "", quantity: "1", stockTracking: false, category: "", icon: null as string | null, tags: [] as string[] }

export default function ArticleCreatePage() {
  const { areaId } = useParams()
  const [searchParams, setSearchParams] = useSearchParams()
  // A label that was printed in advance and was just scanned. The new article gets it.
  const labelCode = searchParams.get("label")
  const labelPath = labelCode && assignLabelPath(labelCode, readSeries(searchParams))
  const navigate = useNavigate()
  const { t } = useTranslation()
  const { selectedInventory: inventory } = useSelectedInventory()
  const [areas, setAreas] = useState<Area[]>([])
  // Opened from an area, the article goes there. Otherwise the area is optional and picked in the form.
  const [selectedArea, setSelectedArea] = useState("")
  const area = areaId ?? selectedArea
  const [shelves, setShelves] = useState<Shelf[]>([])
  const [boxes, setBoxes] = useState<Box[]>([])
  const [categories, setCategories] = useState<ArticleCategory[]>([])
  const [fields, setFields] = useState<CategoryField[]>([])
  const [catalogLoaded, setCatalogLoaded] = useState(false)
  const [selectedCategory, setSelectedCategory] = useState("")
  // A preselected shelf or box only comes with its area in the route, so the form never holds one without an area.
  const [selectedShelf, setSelectedShelf] = useState(() => (areaId ? searchParams.get("shelf") ?? "" : ""))
  const [selectedBox, setSelectedBox] = useState(() => (areaId ? searchParams.get("box") ?? "" : ""))
  // Null until an icon is picked by hand. Until then the article follows the icon of its category.
  const [pickedIcon, setPickedIcon] = useState<string | null>(null)
  const selectedIcon = pickedIcon ?? (categories.find((category) => category.uuid === selectedCategory)?.icon || "Package")
  const [articleName, setArticleName] = useState("")
  const [quantity, setQuantity] = useState("1")
  const [description, setDescription] = useState("")
  const [generatedFieldValues, setGeneratedFieldValues] = useState<
    { field: string; key: string; value: string | number | boolean; notify_on_date: boolean }[]
  >([])
  const [fieldGeneration, setFieldGeneration] = useState(0)
  const [image, setImage] = useState<File | null>(null)
  const [imagePreview, setImagePreview] = useState<string | null>(null)
  const [stockTracking, setStockTracking] = useState(false)
  const [barcodes, setBarcodes] = useState<BarcodeDraft[]>([])
  const [tags, setTags] = useState<Awaited<ReturnType<typeof inventoryApi.listTags>>>([])
  const [selectedTags, setSelectedTags] = useState<string[]>([])
  const templates = useEntryTemplates("article")
  const [requestedTemplate, setRequestedTemplate] = useState(() => searchParams.get("template"))
  const [template, setTemplate] = useState<EntryTemplate | null>(null)
  const [start, setStart] = useState(EMPTY)
  // Whether the article gets the photo of the template. Another photo or none can take its place.
  const [templatePhoto, setTemplatePhoto] = useState(false)
  const formRef = useRef<HTMLFormElement>(null)
  const [error, setError] = useState("")
  const [saving, setSaving] = useState(false)
  // Scaling down a photo takes a moment. Saving meanwhile would leave it out.
  const [preparingPhoto, setPreparingPhoto] = useState(false)

  useEffect(() => {
    void (async () => {
      try {
        const [fetchedAreas, fetchedCategories, fetchedFields, fetchedTags] = await Promise.all([
          inventoryApi.listAreas(),
          inventoryApi.listCategories(),
          inventoryApi.listCategoryFields(),
          inventoryApi.listTags(),
        ])
        setAreas(fetchedAreas)
        setCategories(fetchedCategories)
        setFields(fetchedFields)
        setTags(fetchedTags)
        setCatalogLoaded(true)
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : t("areas.detail.errors.load"))
      }
    })()
  }, [t])

  useEffect(() => {
    if (!area) return
    let active = true
    void (async () => {
      try {
        const [fetchedShelves, fetchedBoxes] = await Promise.all([
          inventoryApi.listShelves({ within: area }),
          inventoryApi.listBoxes({ within: area }),
        ])
        if (!active) return
        // Without what is in areas inside this one: those are chosen as the area.
        setShelves(fetchedShelves.filter((shelf) => shelf.area === area))
        setBoxes(fetchedBoxes.filter((box) => box.area === area))
      } catch (reason) {
        if (active) setError(reason instanceof Error ? reason.message : t("areas.detail.errors.load"))
      }
    })()
    return () => { active = false }
  }, [area, t])

  // The address can name a template. It fills in the form once everything it refers to is there.
  if (requestedTemplate && catalogLoaded && templates) {
    setRequestedTemplate(null)
    const requested = templates.find(({ uuid }) => uuid === requestedTemplate)
    if (requested) startWith(requested)
  }

  const visibleShelves = area ? shelves : []
  const areaOptions = getAreaOptions(areas)
  const areaPath = areaOptions.find((option) => option.area.uuid === area)?.label

  const articleFields = useMemo(() => {
    const globalFields = fields.filter((field) => field.category === null)
    const categoryFields = fields.filter((field) => field.category === selectedCategory)
    return [...globalFields, ...categoryFields.filter((field) => !globalFields.some((global) => global.key === field.key))]
  }, [fields, selectedCategory])
  const stockFields = articleFields.filter((field) => field.key === "minimum_quantity" || field.key === "stock_level")
  const otherFields = articleFields.filter((field) => field.key !== "minimum_quantity" && field.key !== "stock_level")

  function startWith(chosen: EntryTemplate | null) {
    const next = chosen ? {
      name: chosen.entry_name,
      description: chosen.description,
      quantity: String(chosen.quantity),
      stockTracking: chosen.stock_tracking,
      category: chosen.category ?? "",
      icon: chosen.icon || null,
      tags: chosen.tag_details.map(({ uuid }) => uuid),
    } : EMPTY
    setTemplate(chosen)
    setStart(next)
    setArticleName(next.name)
    setDescription(next.description)
    setQuantity(next.quantity)
    setStockTracking(next.stockTracking)
    setSelectedCategory(next.category)
    setPickedIcon(next.icon)
    setSelectedTags(next.tags)
    setGeneratedFieldValues((chosen?.field_values ?? []).flatMap(({ field, key, value }) => value === null ? [] : [{ field, key, value, notify_on_date: false }]))
    setFieldGeneration((generation) => generation + 1)
    setTemplatePhoto(Boolean(chosen?.image))
    if (chosen?.image) {
      setImage(null)
      setImagePreview(null)
    }
  }

  /** Whether something in the form is neither from the template nor empty, and a template would replace it. */
  function hasOwnValues() {
    const current = { name: articleName, description, quantity, stockTracking, category: selectedCategory, icon: pickedIcon, tags: selectedTags }
    if (JSON.stringify(current) !== JSON.stringify(start)) return true
    const form = formRef.current
    if (!form) return false
    const data = new FormData(form)
    return articleFields.some((field) => {
      if (!form.elements.namedItem(fieldInputName(field))) return false
      const preset = generatedFieldValues.find((value) => value.field === field.uuid)?.value ?? ""
      const typed = data.get(fieldInputName(field))?.toString() ?? ""
      return field.field_type === "boolean" ? (typed === "true") !== (preset === true) : typed !== String(preset)
    })
  }

  function chooseTemplate(chosen: EntryTemplate | null) {
    if ((hasOwnValues() || (image && chosen?.image)) && !window.confirm(t("templates.confirmReplace"))) return
    startWith(chosen)
  }

  function applyQuickCreation(result: AIQuickCreationResult) {
    const applicableFields = [
      ...fields.filter((field) => field.category === null),
      ...fields.filter((field) => field.category === result.category_uuid && field.category !== null),
    ]
    const seenKeys = new Set<string>()
    setArticleName(result.name)
    setDescription(result.description)
    setQuantity(String(result.quantity))
    setSelectedCategory(result.category_uuid ?? "")
    setGeneratedFieldValues(
      applicableFields
        .flatMap((field) => {
          if (seenKeys.has(field.key)) return []
          seenKeys.add(field.key)
          const value = result.custom_fields[field.key]
          return value === undefined
            ? []
            : [{ field: field.uuid, key: field.key, value, notify_on_date: false }]
        }),
    )
    setFieldGeneration((generation) => generation + 1)
  }

  function dropLabel() {
    setError("")
    setSearchParams((current) => {
      const next = new URLSearchParams(current)
      next.delete("label")
      return next
    }, { replace: true })
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    // The list of inventories may still be loading. The selection of the last visit is known before.
    const inventoryUuid = inventory?.uuid ?? getSelectedInventoryUuid()
    if (!inventoryUuid) {
      setError(t("articles.page.errors.noInventory"))
      return
    }
    const form = new FormData(event.currentTarget)
    const name = form.get("name")?.toString().trim()
    if (!name) return

    setSaving(true)
    setError("")
    try {
      const fieldValues = articleFields.map((field) => {
        const rawValue = form.get(fieldInputName(field))?.toString()
        return {
          field: field.uuid,
          key: field.key,
          value: field.field_type === "boolean"
            ? rawValue === "true"
            : field.field_type === "number"
              ? rawValue ? Number(rawValue) : null
              : rawValue || "",
          notify_on_date: field.field_type === "date" && form.get(reminderInputName(field)) === "true",
        }
      })
      const payload = new FormData()
      payload.append("name", name)
      /* payload.append("identifier", form.get("identifier")?.toString().trim() || "") */
      payload.append("inventory", inventoryUuid)
      payload.append("area", area)
      payload.append("shelf", selectedShelf)
      payload.append("box", selectedBox)
      payload.append("category", selectedCategory)
      payload.append("quantity", form.get("quantity")?.toString() || "1")
      payload.append("stock_tracking", String(stockTracking))
      payload.append("description", form.get("description")?.toString() || "")
      payload.append("icon", selectedIcon)
      payload.append("field_values", JSON.stringify(fieldValues))
      payload.append("tags", JSON.stringify(selectedTags))
      payload.append("barcodes_input", barcodesPayload(barcodes))
      if (image) payload.append("image", image)
      // Everything else of it is in the form.
      else if (template && templatePhoto) payload.append("template", template.uuid)

      if (labelCode) payload.append("label_code_input", labelCode)

      const article = await createWithLabel(labelCode, { name, type: "article" }, () => inventoryApi.create<Article>("articles", payload))
      if (labelPath) navigate(labelPath, { replace: true, state: assignedState(article) })
      else navigate(selectedBox ? `/app/boxes/${selectedBox}` : article.area ? `/app/areas/${article.area}` : "/app/areas")
    } catch (reason) {
      setError(labelErrorMessage(t, reason, t("areas.detail.errors.save")))
    } finally {
      setSaving(false)
    }
  }

  async function chooseImage(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    if (!file) return
    setPreparingPhoto(true)
    try {
      const compressed = await compressArticleImage(file)
      setImage(compressed)
      setImagePreview(URL.createObjectURL(compressed))
      setError("")
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("imageUpload.processError"))
      event.target.value = ""
    } finally {
      setPreparingPhoto(false)
    }
  }

  return (
    <BaseScreen
      title={t("areas.detail.modal.new", { kind: t("areas.detail.actions.article") })}
      description={areaPath ?? ""}
      actions={
        <AIQuickCreation inventoryUuid={catalogLoaded ? inventory?.uuid : undefined} onApply={applyQuickCreation} />
      }
    >
      <Link to={labelPath || (areaId ? `/app/areas/${areaId}` : "/app/areas")} className="mb-6 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="size-4" /> {t(labelPath ? "assignLabel.back" : "areas.detail.allAreas")}
      </Link>
      <form
        ref={formRef}
        id="article-create-form"
        className="grid grid-cols-1 gap-6 lg:grid-cols-2"
        onSubmit={save}
      >
        {labelCode && <div className="lg:col-span-2">
          <NewLabelNotice label={{ code: labelCode, shown: formatLabelCode(labelCode, inventory?.label_code_grouping), onDrop: dropLabel }} />
        </div>}
        {Boolean(templates?.length) && <div className="lg:col-span-2">
          <TemplatePicker templates={templates} value={template?.uuid ?? ""} onChange={chooseTemplate} />
        </div>}
        <section className="grid content-start gap-5 rounded-xl border bg-muted/15 p-5">
          <h2 className="text-sm font-semibold">{t("articles.page.headings.general")}</h2>
          <Field label={t("areas.detail.fields.name")}><Input name="name" autoFocus required value={articleName} onChange={(event) => setArticleName(event.target.value)} /></Field>
          <Field label={t("areas.detail.fields.quantity")}><Input name="quantity" type="number" min="0" value={quantity} onChange={(event) => setQuantity(event.target.value)} /></Field>
          <label className="flex items-center gap-2 text-sm font-medium">
            <Switch name="stock_tracking" value="true" checked={stockTracking} onCheckedChange={setStockTracking} />
            {t("areas.detail.fields.stockTracking")}
          </label>
          <Field label={t("areas.detail.fields.icon")}>
            <ArticleIconPicker value={selectedIcon} onChange={setPickedIcon} />
          </Field>
          <Field label={t("articles.page.fields.image")}>
            <ImageUploadField
              imageSrc={imagePreview ?? (templatePhoto ? getMediaUrl(template?.image) : null)}
              fileName={image?.name}
              alt={t("articles.page.fields.image")}
              chooseLabel={t("articles.page.fields.chooseImage")}
              replaceLabel={t("articles.page.fields.replaceImage")}
              removeLabel={t("articles.page.fields.removeImage")}
              onChange={(event) => void chooseImage(event)}
              onRemove={() => { setImage(null); setImagePreview(null); setTemplatePhoto(false) }}
            />
          </Field>
        </section>
        <section className="grid content-start gap-5 rounded-xl border bg-muted/15 p-5">
          <h2 className="text-sm font-semibold">{t("articles.page.headings.locationAndCategory")}</h2>
          {/* <Field label={t("articles.page.fields.identifier")}><Input name="identifier" maxLength={30} /></Field> */}
          {!areaId && (
            <Field label={t("articles.page.fields.area")}>
              <Select
                name="area"
                value={selectedArea}
                onValueChange={(value) => {
                  setSelectedArea(value ?? "")
                  setSelectedShelf("")
                  setSelectedBox("")
                  // Drop the previous area's options so none of them can be picked while the new ones load.
                  setShelves([])
                  setBoxes([])
                }}
              >
                <SelectTrigger className="w-full">
                  <SelectValue placeholder={t("articles.page.noArea")}>
                    {selectedArea ? areaPath ?? selectedArea : t("articles.page.noArea")}
                  </SelectValue>
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="">{t("articles.page.noArea")}</SelectItem>
                  {areaOptions.map((option) => <SelectItem key={option.area.uuid} value={option.area.uuid}>{option.label}</SelectItem>)}
                </SelectContent>
              </Select>
            </Field>
          )}
          <SearchableOptionPicker
            label={t("areas.detail.fields.category")}
            options={[
              { id: "", label: t("areas.detail.noCategory") },
              ...categories.map((category) => ({
                id: category.uuid,
                label: getCategoryLabel(category.name),
              })),
            ]}
            value={selectedCategory}
            onChange={setSelectedCategory}
            placeholder={t("articles.page.searchCategoriesPlaceholder")}
            emptyLabel={t("articles.page.noCategoriesFound")}
          />
          <ArticleLocationPicker
            shelves={visibleShelves}
            boxes={area ? boxes : []}
            selectedShelf={selectedShelf}
            selectedBox={selectedBox}
            onShelfChange={setSelectedShelf}
            onBoxChange={setSelectedBox}
          />
        </section>
        <section className="grid gap-5 rounded-xl border p-5 lg:col-span-2">
          <Field label={t("areas.detail.fields.description")}><textarea name="description" rows={5} value={description} onChange={(event) => setDescription(event.target.value)} className="w-full rounded-lg border border-input bg-transparent px-3 py-2 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50" /></Field>
          <BarcodeListField value={barcodes} onChange={setBarcodes} />
          <TagSelector
            tags={tags}
            value={selectedTags}
            onChange={setSelectedTags}
            label={
                <span className="inline-flex items-center gap-2">
                  <TagsIcon className="size-4" />
                  {t("inventoryTags.label")}
                </span>
              }
          />
          <CategoryFields key={`other-${fieldGeneration}-${selectedCategory}`} fields={otherFields} values={generatedFieldValues} />
          {stockTracking && <CategoryFields key={`stock-${fieldGeneration}-${selectedCategory}`} fields={stockFields} values={generatedFieldValues} className="border-t pt-5" />}
        </section>
      </form>
      <SaveBar form="article-create-form" saving={saving || preparingPhoto} error={error}>{saving ? t("saving") : t("articleCreate.save")}</SaveBar>
    </BaseScreen>
  )
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return <label className="grid gap-1.5 text-sm font-medium">{label}{children}</label>
}

