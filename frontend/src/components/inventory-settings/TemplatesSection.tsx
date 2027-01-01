import { useCallback, useEffect, useState, type ChangeEvent, type FormEvent, type ReactNode } from "react"
import { Pencil, Plus, Trash2 } from "lucide-react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import { ArticleIconPicker } from "@/components/inventory/articles/article-icon-picker"
import { askConfirm } from "@/components/confirm/confirm"
import { CategoryFields } from "@/components/inventory/categories/category-fields"
import { ImageUploadField } from "@/components/inventory/articles/image-upload-field"
import { InventoryModal } from "@/components/inventory/shared/inventory-modal"
import { SearchableOptionPicker } from "@/components/inventory/shared/searchable-option-picker"
import { TagSelector } from "@/components/inventory/categories/tag-selector"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { MarkdownEditor } from "@/components/ui/markdown-editor"
import { Switch } from "@/components/ui/switch"
import { getMediaUrl } from "@/utils/api/base"
import { inventoryApi, type ArticleCategory, type CategoryField, type EntryTemplate, type InventoryEntry, type Tag } from "@/utils/api/inventory"
import { compressArticleImage } from "@/utils/article-image"
import { getArticleIcon } from "@/utils/article-icons"
import { readFieldValue } from "@/utils/field-values"
import { getCategoryLabel } from "@/utils/i18n-labels"
import { canPreset, templateError, templateExtras } from "@/utils/templates"

const TYPES: InventoryEntry["type"][] = ["article", "box", "shelf", "area"]
// Only articles have a stock.
const STOCK_FIELDS = ["minimum_quantity", "stock_level"]

type Catalog = { categories: ArticleCategory[]; fields: CategoryField[]; tags: Tag[] }

/** The templates for new entries of an inventory, for everybody who may edit it. */
export function TemplatesSection({ inventoryUuid }: { inventoryUuid: string }) {
  const { t, i18n } = useTranslation()
  const [templates, setTemplates] = useState<EntryTemplate[] | null>(null)
  const [catalog, setCatalog] = useState<Catalog>({ categories: [], fields: [], tags: [] })
  const [edited, setEdited] = useState<EntryTemplate | "new" | null>(null)
  const [error, setError] = useState("")

  const load = useCallback(() => inventoryApi.listTemplates(inventoryUuid).then(
    (loaded) => { setTemplates(loaded); setError("") },
    (reason: unknown) => setError(reason instanceof Error ? reason.message : t("templates.errors.load")),
  ), [inventoryUuid, t])

  useEffect(() => {
    void load()
    void Promise.all([inventoryApi.listCategories(), inventoryApi.listCategoryFields(), inventoryApi.listTags()]).then(
      ([categories, fields, tags]) => setCatalog({ categories, fields, tags }),
      (reason: unknown) => setError(reason instanceof Error ? reason.message : t("templates.errors.load")),
    )
  }, [load, t])

  async function remove(template: EntryTemplate) {
    if (!await askConfirm({
      title: t("templates.deleteQuestion.title"),
      text: t("templates.deleteQuestion.text", { name: template.name }),
      action: t("actions.delete"),
      destructive: true,
    })) return
    try {
      await inventoryApi.deleteTemplate(template.uuid)
      await load()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("templates.errors.delete"))
    }
  }

  return (
    <section className="grid max-w-3xl gap-5">
      {error && <p role="alert" className="rounded-lg bg-destructive/10 p-3 text-sm text-destructive">{error}</p>}
      <Button type="button" className="justify-self-start" onClick={() => setEdited("new")}><Plus />{t("templates.new")}</Button>
      {templates?.length === 0 && <p className="rounded-2xl border border-dashed bg-muted/20 p-8 text-center text-sm text-muted-foreground">{t("templates.empty")}</p>}
      <ul className="grid gap-2">
        {templates?.map((template) => {
          const Icon = getArticleIcon(template.icon)
          return (
            <li key={template.uuid} className="flex flex-wrap items-center gap-3 rounded-lg border p-3">
              <span className="grid size-11 shrink-0 place-items-center overflow-hidden rounded-lg bg-primary/10 text-primary">
                {template.image_small
                  ? <img src={getMediaUrl(template.image_small) ?? undefined} alt="" className="size-full object-cover" />
                  : <Icon className="size-5" />}
              </span>
              <div className="min-w-0 flex-1 basis-40">
                <p className="font-medium break-words">{template.name}</p>
                <p className="text-sm text-muted-foreground">
                  {[t(`search.types.${template.type}`), templateExtras(template, t, i18n.language)].filter(Boolean).join(" · ")}
                </p>
              </div>
              <div className="flex items-center gap-1">
                {template.type === "article" && (
                  <Button nativeButton={false} variant="outline" size="sm" render={<Link to={`/app/articles/new?template=${template.uuid}`} />}>
                    <Plus />{t("templates.createArticle")}
                  </Button>
                )}
                <Button type="button" variant="ghost" size="icon-sm" aria-label={t("templates.edit", { name: template.name })} onClick={() => setEdited(template)}><Pencil /></Button>
                <Button type="button" variant="ghost" size="icon-sm" aria-label={t("templates.delete", { name: template.name })} onClick={() => void remove(template)}><Trash2 /></Button>
              </div>
            </li>
          )
        })}
      </ul>
      {edited && (
        <TemplateForm
          inventoryUuid={inventoryUuid}
          template={edited === "new" ? null : edited}
          catalog={catalog}
          onClose={() => setEdited(null)}
          onSaved={() => { setEdited(null); void load() }}
        />
      )}
    </section>
  )
}

function TemplateForm({ inventoryUuid, template, catalog, onClose, onSaved }: {
  inventoryUuid: string
  template: EntryTemplate | null
  catalog: Catalog
  onClose: () => void
  onSaved: () => void
}) {
  const { t } = useTranslation()
  const [type, setType] = useState<InventoryEntry["type"]>(template?.type ?? "article")
  const [description, setDescription] = useState(template?.description ?? "")
  const [category, setCategory] = useState(template?.category ?? "")
  const [tags, setTags] = useState(template?.tag_details.map(({ uuid }) => uuid) ?? [])
  const [icon, setIcon] = useState(template?.icon ?? "")
  const [stockTracking, setStockTracking] = useState(template?.stock_tracking ?? false)
  // Null leaves the stored photo as it is, "none" removes it.
  const [photo, setPhoto] = useState<{ file: File; preview: string } | "none" | null>(null)
  // Scaling down a photo takes a moment. Saving meanwhile would leave it out.
  const [preparingPhoto, setPreparingPhoto] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")

  const isArticle = type === "article"
  const stored = (template?.field_values ?? []).map((value) => ({ ...value, notify_on_date: false }))
  const fields = catalog.fields.filter((field) =>
    canPreset(field)
    && (field.category === null || field.category === category)
    && (!STOCK_FIELDS.includes(field.key) || (isArticle && stockTracking)))

  async function choosePhoto(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    if (!file) return
    setPreparingPhoto(true)
    try {
      const compressed = await compressArticleImage(file)
      setPhoto({ file: compressed, preview: URL.createObjectURL(compressed) })
      setError("")
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("imageUpload.processError"))
      event.target.value = ""
    } finally {
      setPreparingPhoto(false)
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const data = new FormData(form)
    const text = (name: string) => data.get(name)?.toString().trim() ?? ""
    const values = fields
      .flatMap((field) => readFieldValue(form, field))
      // Every form starts with switches that are off, so only one that was off on purpose is stored as such.
      .filter(({ field, value }) => value !== false || stored.some((other) => other.field === field && other.value === false))
      .map(({ field, value }) => ({ field, value }))
    const payload = new FormData()
    if (!template) {
      payload.append("inventory", inventoryUuid)
      payload.append("type", type)
    }
    payload.append("name", text("name"))
    payload.append("entry_name", text("entry_name"))
    payload.append("description", text("description"))
    payload.append("category", category)
    payload.append("tags", JSON.stringify(tags))
    payload.append("field_values_input", JSON.stringify(values))
    if (isArticle) {
      payload.append("icon", icon)
      payload.append("quantity", text("quantity") || "1")
      payload.append("stock_tracking", String(stockTracking))
    }
    if (photo === "none") payload.append("image", "")
    else if (photo) payload.append("image", photo.file)
    setSaving(true)
    setError("")
    try {
      if (template) await inventoryApi.updateTemplate(template.uuid, payload)
      else await inventoryApi.createTemplate(payload)
      onSaved()
    } catch (reason) {
      setError(templateError(reason, t))
      setSaving(false)
    }
  }

  return (
    <InventoryModal
      title={t(template ? "templates.editTitle" : "templates.new")}
      open
      submitting={saving || preparingPhoto}
      submittingLabel={t(saving ? "saving" : "save")}
      onClose={onClose}
      onSubmit={save}
    >
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <Field label={t("templates.name")}><Input autoFocus name="name" required maxLength={100} defaultValue={template?.name} /></Field>
      <Field label={t("templates.type")}>
        <select
          name="type"
          value={type}
          disabled={template !== null}
          onChange={(event) => setType(event.target.value as InventoryEntry["type"])}
          className="h-10 rounded-lg border bg-background px-3 font-normal disabled:opacity-60"
        >
          {TYPES.map((option) => <option key={option} value={option}>{t(`search.types.${option}`)}</option>)}
        </select>
      </Field>
      <Field label={t("templates.entryName")}><Input name="entry_name" maxLength={255} defaultValue={template?.entry_name} /></Field>
      {/* As the description in upstream's dialog of a box: rendered, and a field once it is edited. */}
      <div className="grid gap-1.5 text-sm font-medium">
        <p>{t("areas.detail.fields.description")}</p>
        <div className="font-normal">
          <MarkdownEditor name="description" label={t("areas.detail.fields.description")} rows={3} maxLength={750} value={description} onChange={setDescription} showApplyButton={false} />
        </div>
      </div>
      <SearchableOptionPicker
        label={t("areas.detail.fields.category")}
        options={[
          { id: "", label: t("areas.detail.noCategory") },
          ...catalog.categories.map(({ uuid, name }) => ({ id: uuid, label: getCategoryLabel(name) })),
        ]}
        value={category}
        onChange={setCategory}
        placeholder={t("articles.page.searchCategoriesPlaceholder")}
        emptyLabel={t("articles.page.noCategoriesFound")}
      />
      {isArticle && <>
        <Field label={t("areas.detail.fields.quantity")}><Input name="quantity" type="number" min="0" defaultValue={template?.quantity ?? 1} /></Field>
        <label className="flex items-center gap-2 text-sm font-medium">
          <Switch checked={stockTracking} onCheckedChange={setStockTracking} />
          {t("areas.detail.fields.stockTracking")}
        </label>
        <div className="grid gap-1.5 text-sm font-medium">
          {t("areas.detail.fields.icon")}
          <ArticleIconPicker value={icon} onChange={setIcon} emptyLabel={t("templates.iconOfCategory")} />
        </div>
      </>}
      <TagSelector tags={catalog.tags} value={tags} onChange={setTags} />
      <div className="grid gap-1.5 text-sm font-medium">
        {t("articles.page.fields.image")}
        <ImageUploadField
          imageSrc={photo === "none" ? null : photo?.preview ?? getMediaUrl(template?.image)}
          fileName={photo && photo !== "none" ? photo.file.name : undefined}
          alt={t("articles.page.fields.image")}
          chooseLabel={t("articles.page.fields.chooseImage")}
          replaceLabel={t("articles.page.fields.replaceImage")}
          removeLabel={t("articles.page.fields.removeImage")}
          onChange={(event) => void choosePhoto(event)}
          onRemove={() => setPhoto("none")}
        />
      </div>
      <CategoryFields fields={fields} values={stored} reminders={false} />
    </InventoryModal>
  )
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return <label className="grid gap-1.5 text-sm font-medium">{label}{children}</label>
}
