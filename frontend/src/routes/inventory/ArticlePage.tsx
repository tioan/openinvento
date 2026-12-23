import { useCallback, useEffect, useEffectEvent, useId, useLayoutEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react"
import { ArrowLeft, Download, FileText, Info, Paperclip, Plus, Tags, Trash2, Upload } from "lucide-react"
import { Link, useBlocker, useNavigate, useParams, useSearchParams } from "react-router"
import { Button } from "@/components/ui/button"
import { Popover, PopoverContent, PopoverDescription, PopoverTrigger } from "@/components/ui/popover"
import { Switch } from "@/components/ui/switch"
import { removeFavorite } from "@/utils/favorites"
import { ArticleIconPicker } from "@/components/inventory/article-icon-picker"
import { getArticleIcon } from "@/utils/article-icons"
import { subscribeToArticleQuantity } from "@/utils/article-quantity"
import { ImageUploadField } from "@/components/inventory/image-upload-field"
import { BarcodeListField } from "@/components/inventory/barcode-list-field"
import { CategoryFields } from "@/components/inventory/category-fields"
import { barcodesPayload, toBarcodeDrafts, type BarcodeDraft } from "@/utils/barcodes"
import { FullscreenImagePreview } from "@/components/inventory/fullscreen-image-preview"
import { ArticleImageGallery } from "@/components/inventory/article-image-gallery"
import { ArticlePhotos } from "@/components/inventory/article-photos"
import { inventoryApi, type Area, type Article, type ArticleAttachment, type ArticleCategory, type CategoryField, type Box, type Shelf } from "@/utils/api/inventory"
import { getCategoryLabel, getFieldLabel } from "@/utils/i18n-labels"
import { useTranslation } from "react-i18next"
import { compressArticleImage } from "@/utils/article-image"
import { getMediaUrl } from "@/utils/api/base"
import { EntryHistoryCard } from "@/components/inventory/entry-history"
import Slot from "@/slots/Slot"
import { SaveBar } from "@/components/inventory/save-bar"
import { TagSelector } from "@/components/inventory/tag-selector"
import type { PiecesState, Tag } from "@/utils/api/inventory"
import { ArticlePieces } from "@/components/inventory/article-pieces"
import { GonePiecesDialog } from "@/components/inventory/gone-pieces-dialog"
import { pieceErrorMessage, piecesInStock, SERIAL_NUMBER_KEY } from "@/utils/pieces"
import { getBoxOptions } from "@/utils/boxes"

// A link can lead from one article to another. The key starts over then, because the form keeps its values otherwise.
export default function ArticlePage() {
  const { articleId } = useParams()
  return <ArticleDetails key={articleId} articleId={articleId} />
}

function ArticleDetails({ articleId }: { articleId: string | undefined }) {
  const [searchParams] = useSearchParams()
  const navigate = useNavigate()
  const {t} = useTranslation()

  const [article, setArticle] = useState<Article | null>(null)
  const [areas, setAreas] = useState<Area[]>([])
  const [shelves, setShelves] = useState<Shelf[]>([])
  const [boxes, setBoxes] = useState<Box[]>([])
  const [categories, setCategories] = useState<ArticleCategory[]>([])
  const [categoryFields, setCategoryFields] = useState<CategoryField[]>([])
  const [globalFields, setGlobalFields] = useState<CategoryField[]>([])
  const [selectedGlobalFieldIds, setSelectedGlobalFieldIds] = useState<Set<string>>(new Set())
  const [removedGlobalFieldIds, setRemovedGlobalFieldIds] = useState<Set<string>>(new Set())
  const [error, setError] = useState("")
  const [saving, setSaving] = useState(false)
  const [stockTracking, setStockTracking] = useState(false)

  const [selectedArea, setSelectedArea] = useState<string | null>(null)
  const [selectedCategory, setSelectedCategory] = useState<string | null>(null)
  const [selectedShelf, setSelectedShelf] = useState<string | null>(null)
  const [selectedBox, setSelectedBox] = useState<string | null>(null)
  const [selectedIcon, setSelectedIcon] = useState<string | null>(null)
  const [image, setImage] = useState<File | null>(null)
  const [imageChanged, setImageChanged] = useState(false)
  const [imagePreview, setImagePreview] = useState<string | null>(null)
  const [barcodes, setBarcodes] = useState<BarcodeDraft[]>([])
  const [tags, setTags] = useState<Tag[]>([])
  const [selectedTags, setSelectedTags] = useState<string[]>([])
  const [attachments, setAttachments] = useState<ArticleAttachment[]>([])
  const [attachmentBusy, setAttachmentBusy] = useState(false)
  const [pieces, setPieces] = useState<PiecesState | null>(null)
  // Set while the page asks which pieces are gone, before it saves a lower quantity.
  const [goneQuestion, setGoneQuestion] = useState<{ quantity: number; count: number; unrecorded: number } | null>(null)
  const formRef = useRef<HTMLFormElement>(null)
  const typedQuantity = useRef<string | null>(null)
  const attachmentInputId = useId()
  const imageInputId = useId()
  const [unsavedChanges, setUnsavedChanges] = useState(false)
  const [pendingNavigation, setPendingNavigation] = useState<string | null>(null)
  // React Router calls this when a navigation starts, so the warning is set like in an event handler.
  const shouldBlock = useCallback(() => {
    if (!unsavedChanges) return false
    setError(t("articles.page.errors.unsavedChanges"))
    return true
  }, [t, unsavedChanges])
  const blocker = useBlocker(shouldBlock)

  useEffect(() => {
    if (blocker.state === "blocked") blocker.reset()
  }, [blocker])

  useEffect(() => {
    if (!unsavedChanges) return
    const warnBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ""
    }
    window.addEventListener("beforeunload", warnBeforeUnload)
    return () => window.removeEventListener("beforeunload", warnBeforeUnload)
  }, [unsavedChanges])

  // The form gets the new quantity, so saving it doesn't bring back the old one.
  const changedWhileLoading = useRef(new Map<string, number>())
  useEffect(() => subscribeToArticleQuantity((change) => {
    changedWhileLoading.current.set(change.article, change.quantity)
    setArticle((current) => current?.uuid === change.article ? { ...current, quantity: change.quantity } : current)
  }), [])

  // Navigates once the saved state has rendered, so the blocker no longer sees unsaved changes. The target
  // is always another route, which unmounts this page, so pendingNavigation needs no reset.
  useEffect(() => {
    if (!pendingNavigation || unsavedChanges) return
    navigate(pendingNavigation)
  }, [navigate, pendingNavigation, unsavedChanges])

  // Error texts only: a change of the language must not reload the article and drop unsaved edits.
  const translate = useEffectEvent((key: string) => t(key))
  useEffect(() => { void (async () => { 
    try {
      if (!articleId) throw new Error(translate("articles.page.errors.load"))
      changedWhileLoading.current.clear()
      const [fetchedArticle, fetchedAreas, fetchedCategories, fetchedFields, fetchedTags] = await Promise.all([
        inventoryApi.getEntry<Article>(articleId),
        inventoryApi.listAreas(),
        inventoryApi.listCategories(),
        inventoryApi.listCategoryFields(),
        inventoryApi.listTags(),
      ])
      const [nextShelves, nextBoxes] = fetchedArticle?.area
        ? await Promise.all([
            inventoryApi.listShelves({ within: fetchedArticle.area }),
            inventoryApi.listBoxes({ within: fetchedArticle.area }),
          ])
        : [[], []]
      // The answer can be older than a change that was made while it was on its way.
      setArticle(fetchedArticle && {
        ...fetchedArticle,
        quantity: changedWhileLoading.current.get(fetchedArticle.uuid) ?? fetchedArticle.quantity,
      })
      setStockTracking(fetchedArticle?.stock_tracking ?? false)
      setSelectedArea(fetchedArticle?.area ?? null)
      setSelectedCategory(fetchedArticle?.category ?? null)
      setSelectedShelf(fetchedArticle?.shelf ?? null)
      setSelectedBox(fetchedArticle?.box ?? null)
      setSelectedIcon(fetchedArticle?.icon ?? null)
      setBarcodes(toBarcodeDrafts(fetchedArticle?.barcodes))
      setTags(fetchedTags)
      setSelectedTags(fetchedArticle?.tag_details?.map((tag) => tag.uuid) ?? [])
      setAreas(fetchedAreas);
      setShelves(nextShelves); 
      setBoxes(nextBoxes)
      setCategories(fetchedCategories)
      setCategoryFields(fetchedFields.filter((field) => field.category !== null))
      const fetchedGlobalFields = fetchedFields.filter((field) => field.category === null)
      setGlobalFields(fetchedGlobalFields)
      setSelectedGlobalFieldIds(new Set(
        fetchedGlobalFields
          .filter((field) => fetchedArticle?.field_values.some((value) => value.field === field.uuid))
          .map((field) => field.uuid),
      ))
      setRemovedGlobalFieldIds(new Set())
      // Load pieces and attachments last: if this fails, the form still holds the article's location and category,
      // so saving another change doesn't clear them.
      if (fetchedArticle) await Promise.all([
        inventoryApi.getPieces(fetchedArticle.uuid).then(setPieces),
        inventoryApi.listArticleAttachments(fetchedArticle.uuid).then(setAttachments),
      ])
    }
    catch (reason) {
      setError(reason instanceof Error ? reason.message : translate("articles.page.errors.load")) } })()
    }, [articleId])
  
  
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!article) return
    const quantity = Number(new FormData(event.currentTarget).get("quantity") || 0)
    const recorded = pieces ? piecesInStock(pieces).length : 0
    if (recorded > 0 && quantity < article.quantity) {
      setGoneQuestion({
        quantity,
        // More pieces than stock: those that were too many before are gone too.
        count: Math.max(article.quantity, recorded) - quantity,
        unrecorded: Math.max(article.quantity - recorded, 0),
      })
      return
    }
    void saveArticle(event.currentTarget)
  }

  async function saveArticle(formElement: HTMLFormElement, gonePieces: string[] = []) {
    if (!article) return
    const form = new FormData(formElement)
    const value = (key: string) => form.get(key)?.toString() || null
    setSaving(true); setError("")
    try {
      const activeFieldIds = new Set(articleFields.map((field) => field.uuid))
      const fieldValues = [
        ...article.field_values.filter((fieldValue) =>
          !activeFieldIds.has(fieldValue.field) && !removedGlobalFieldIds.has(fieldValue.field),
        ),
        ...articleFields.flatMap((field) => {
          const previous = article.field_values.find((fieldValue) => fieldValue.field === field.uuid)
          const valueControl = formElement.elements.namedItem(`custom_${field.key}`)
          const notifyControl = formElement.elements.namedItem(`notify_date_${field.key}`)
          if (!valueControl && !previous) return []

          const rawValue = form.get(`custom_${field.key}`)?.toString()
          const value = !valueControl
            ? previous?.value ?? null
            : field.field_type === "boolean"
              ? rawValue === "true"
              : field.field_type === "number"
                ? rawValue ? Number(rawValue) : null
                : rawValue ?? ""
          const notifyOnDate = field.field_type !== "date"
            ? false
            : notifyControl
              ? form.get(`notify_date_${field.key}`) === "true"
              : previous?.notify_on_date ?? false

          return [{ field: field.uuid, key: field.key, value, notify_on_date: notifyOnDate }]
        }),
      ]
      const payload = new FormData()
      payload.append("name", form.get("name")?.toString().trim() || "")
      payload.append("identifier", form.get("identifier")?.toString().trim() || "")
      payload.append("description", form.get("description")?.toString() || "")
      payload.append("quantity", form.get("quantity")?.toString() || "0")
      payload.append("stock_tracking", String(stockTracking))
      payload.append("area", value("area") || "")
      payload.append("shelf", value("shelf") || "")
      payload.append("box", value("box") || "")
      payload.append("category", value("category") || "")
      payload.append("field_values", JSON.stringify(fieldValues))
      payload.append("tags", JSON.stringify(selectedTags))
      payload.append("field_values_remove_input", JSON.stringify([...removedGlobalFieldIds]))
      payload.append("barcodes_input", barcodesPayload(barcodes))
      payload.append("icon", selectedIcon || "")
      if (gonePieces.length > 0) payload.append("gone_pieces", JSON.stringify(gonePieces))
      if (image) payload.append("image", image)
      else if (imageChanged) payload.append("image", "")

      const next = await inventoryApi.update<Article>("articles", article.uuid, payload)

      setUnsavedChanges(false)
      setArticle(next);
      setBarcodes(toBarcodeDrafts(next.barcodes))
      window.dispatchEvent(new Event("openinvento:inventory-moved"))

      // Redirect to the area page if the article was saved successfully
      setPendingNavigation(next.box ? `/app/boxes/${next.box}` : next.area ? `/app/areas/${next.area}` : "/app/areas")

    } catch (reason) {
      setError(pieceErrorMessage(t, reason, t("articles.page.errors.save")))
    }
    finally { setSaving(false) }
  }

  // The pieces are saved apart from the form, so the form gets the new quantity and loses the serial number.
  // A quantity that was typed but not saved stays, although the field starts over with the new one.
  function changePieces(next: PiecesState) {
    const unsaved = unsavedQuantity()
    // The field only starts over if the quantity changes.
    if (unsaved !== null && next.quantity !== article?.quantity) typedQuantity.current = String(unsaved)
    setPieces(next)
    setArticle((current) => current && {
      ...current,
      quantity: next.quantity,
      field_values: next.pieces.length > 0 && next.field_serial_number === null
        ? current.field_values.filter((value) => value.key !== SERIAL_NUMBER_KEY)
        : current.field_values,
    })
  }

  useLayoutEffect(() => {
    const input = formRef.current?.elements.namedItem("quantity")
    if (typedQuantity.current !== null && input instanceof HTMLInputElement) input.value = typedQuantity.current
    typedQuantity.current = null
  }, [article?.quantity])

  // A module that changes the quantity can also have recorded pieces or marked some as gone.
  // While they load, the form gets the new quantity, so they are applied to the page as it is then.
  const applyPieces = useEffectEvent(changePieces)
  const latestReload = useRef(0)
  const reloadPieces = useEffectEvent(async (changed: string) => {
    if (article?.uuid !== changed) return
    const reload = ++latestReload.current
    try {
      const next = await inventoryApi.getPieces(changed)
      if (reload === latestReload.current) applyPieces(next)
    } catch {
      // The card keeps the old pieces until the page is loaded again.
    }
  })
  useEffect(() => subscribeToArticleQuantity((change) => void reloadPieces(change.article)), [])

  /** What is typed into a field of the form, or null if the form doesn't show it. */
  const typed = (name: string) =>
    formRef.current ? new FormData(formRef.current).get(name)?.toString().trim() ?? null : null

  function unsavedQuantity() {
    const quantity = typed("quantity")
    return quantity && article && Number(quantity) !== article.quantity ? Number(quantity) : null
  }

  // Another category can be selected but not saved. The server still has the number then, and takes it over.
  const typedSerialNumber = () => typed(`custom_${SERIAL_NUMBER_KEY}`) ?? pieces?.field_serial_number ?? ""

  // The first pieces take over the stored number, so a corrected one that isn't saved yet is stored before.
  async function storeTypedSerialNumber() {
    const stored = pieces?.field_serial_number
    const number = typedSerialNumber()
    if (!article || !stored || stored === number) return
    await inventoryApi.update("articles", article.uuid, {
      field_values: article.field_values
        .filter((value) => value.key === SERIAL_NUMBER_KEY && String(value.value ?? "").trim() === stored)
        .map((value) => ({ ...value, value: number })),
    })
  }

  async function chooseImage(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    if (!file) return
    try {
      const compressed = await compressArticleImage(file)
      setImage(compressed)
      setImagePreview(URL.createObjectURL(compressed))
      setImageChanged(true)
      setError("")
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("imageUpload.processError"))
      event.target.value = ""
    }
  }

  function removeImage() {
    setImage(null)
    setImagePreview(null)
    setImageChanged(true)
    setUnsavedChanges(true)
  }

  async function uploadAttachment(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ""
    if (!file || !article) return
    setAttachmentBusy(true)
    setError("")
    try {
      const uploaded = await inventoryApi.uploadArticleAttachment(article.uuid, file)
      setAttachments((current) => [...current, uploaded])
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("articles.page.attachments.uploadError"))
    } finally {
      setAttachmentBusy(false)
    }
  }

  async function uploadImages(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files ?? [])
    event.target.value = ""
    if (!article || files.length === 0) return
    setAttachmentBusy(true)
    setError("")
    try {
      const uploaded: ArticleAttachment[] = []
      for (const file of files) uploaded.push(await inventoryApi.uploadArticleAttachment(article.uuid, file))
      setAttachments((current) => [...current, ...uploaded])
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("articles.page.attachments.uploadError"))
    } finally {
      setAttachmentBusy(false)
    }
  }

  async function deleteAttachment(attachment: ArticleAttachment) {
    try {
      await inventoryApi.removeArticleAttachment(attachment.id)
      setAttachments((current) => current.filter((item) => item.id !== attachment.id))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("articles.page.attachments.deleteError"))
    }
  }

  async function remove() {
    if (!article || !window.confirm(t("articles.page.confirmDelete", { name: article.name }))) return;
    try {
      await inventoryApi.remove("articles", article.uuid); 
      window.dispatchEvent(new Event("openinvento:inventory-moved"))
      removeFavorite(`article:${article.uuid}`); 
      setUnsavedChanges(false)
      setPendingNavigation(article.area ? `/app/areas/${article.area}` : "/app/areas") 
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("articles.page.errors.delete")) 
    } 
  }


  if (!article) return <section><Link to="/app/areas" className="inline-flex items-center gap-1 text-sm text-muted-foreground"><ArrowLeft className="size-4" /> {t("articles.page.areas")}</Link><p className="mt-6 text-muted-foreground">{error || t("articles.page.loading")}</p></section>
  
  const relevantShelves = shelves.filter((shelf) => !selectedArea || shelf.area === selectedArea)
  const relevantBoxes = boxes.filter((box) => !selectedArea || box.area === selectedArea)
  // With pieces, the serial numbers are only there. A value can come back with an earlier category, though.
  const isShown = (field: CategoryField) =>
    field.key !== SERIAL_NUMBER_KEY || !pieces?.pieces.length || pieces.field_serial_number !== null
  const shownCategoryFields = categoryFields.filter((field) => field.category === selectedCategory && isShown(field))
  const shownGlobalFields = globalFields.filter((field) => selectedGlobalFieldIds.has(field.uuid) && isShown(field))
  const articleFields = [...shownCategoryFields, ...shownGlobalFields]
  const availableGlobalFields = globalFields.filter((field) => !selectedGlobalFieldIds.has(field.uuid) && isShown(field))
  const imageAttachments = attachments.filter((attachment) => attachment.is_image)
  const fileAttachments = attachments.filter((attachment) => !attachment.is_image)
  // A chosen or removed image shows at once, before it is saved.
  const shownImage = imageChanged ? imagePreview : getMediaUrl(article.image) || null

  return (
    <section className="w-full">
      <Link 
        to={article.area ? `/app/areas/${article.area}` : "/app/areas"} 
        className="mb-6 inline-flex items-center gap-1 text-sm text-muted-foreground transition-colors hover:text-foreground"
      >
        <ArrowLeft className="size-4" /> {t("articles.page.backToArea")}
      </Link>

      <div className="rounded-2xl sm:p-6 lg:p-8">
        {/* Article Header */}
        <div className="mb-8 flex flex-col gap-5 border-b pb-6 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex min-w-0 items-center gap-3">
            {shownImage ? (
              <FullscreenImagePreview
                imageSrc={shownImage}
                alt={article.name}
                className="grid size-11 shrink-0 place-items-center overflow-hidden rounded-xl bg-primary/10 text-primary focus-visible:ring-3 focus-visible:ring-ring/50 sm:size-12"
              />
            ) : (
              <span className="grid size-11 shrink-0 place-items-center overflow-hidden rounded-xl bg-primary/10 text-primary sm:size-12">
                {(() => { const Icon = getArticleIcon(article.icon); return <Icon /> })()}
              </span>
            )}
            <div className="min-w-0">
              <p className="text-sm text-muted-foreground">{t("articles.page.headings.articleDetails")}</p>
              <h1 className="truncate text-2xl font-semibold tracking-tight">{article.name}</h1>
            </div>
          </div>
          
          <div className="flex flex-wrap gap-2 sm:shrink-0">
            <Button className="flex-1 sm:flex-none px-4 py-4" variant="destructive" onClick={() => void remove()}>
              {t("articles.page.delete")}
            </Button>
          </div>
        </div>

        <form ref={formRef} id="article-details-form" className="flex flex-col gap-6" onChange={() => setUnsavedChanges(true)} onSubmit={save}>
          {/* Core Details and Location */}
          <div className="grid gap-6 lg:grid-cols-2">
            <div className="grid content-start gap-4 rounded-xl border bg-muted/15 p-4 sm:p-5">
              <h2 className="text-sm font-semibold">{t("articles.page.headings.general")}</h2>
              <Field label={t("articles.page.fields.name")}>
                <input name="name" defaultValue={article.name} required />
              </Field>

              <Field label={t("articles.page.fields.quantity")}>
                {/* The key: a new default value alone doesn't change what the field shows. */}
                <input key={article.quantity} name="quantity" type="number" min="0" defaultValue={article.quantity} />
              </Field>

              <label className="flex items-center gap-2 text-sm font-medium">
                <Switch
                  name="stock_tracking"
                  value="true"
                  checked={stockTracking}
                  onCheckedChange={setStockTracking}
                />
                {t("articles.page.fields.stockTracking")}
              </label>
              <Field label={t("articles.page.fields.icon")}>
                <ArticleIconPicker
                  value={selectedIcon}
                  onChange={(icon) => { setSelectedIcon(icon); setUnsavedChanges(true) }}
                />
              </Field>
              <Field label={t("articles.page.fields.image")}>
                <ImageUploadField
                  imageSrc={shownImage}
                  fileName={image?.name}
                  alt={t("articles.page.fields.image")}
                  chooseLabel={t("articles.page.fields.chooseImage")}
                  replaceLabel={t("articles.page.fields.replaceImage")}
                  removeLabel={t("articles.page.fields.removeImage")}
                  onChange={(event) => void chooseImage(event)}
                  onRemove={removeImage}
                />
              </Field>
            </div>

            <div className="grid content-start gap-4 rounded-xl border bg-muted/15 p-4 sm:p-5">
              <h2 className="text-sm font-semibold">{t("articles.page.headings.locationAndCategory")}</h2>
              <Field label={t("articles.page.fields.area")}>
                <select
                  name="area"
                  value={selectedArea ?? ""}
                  onChange={(event) => {
                    const area = event.target.value || null
                    setSelectedArea(area)
                    setSelectedShelf(null)
                    setSelectedBox(null)
                    if (area) {
                      void Promise.all([
                        inventoryApi.listShelves({ within: area }),
                        inventoryApi.listBoxes({ within: area }),
                      ]).then(([fetchedShelves, fetchedBoxes]) => {
                        setShelves(fetchedShelves)
                        setBoxes(fetchedBoxes)
                      })
                    } else {
                      setShelves([])
                      setBoxes([])
                    }
                  }}
                >
                  <option value="">{t("articles.page.noArea")}</option>
                  {areas.map((area) => (
                    <option key={area.uuid} value={area.uuid}>
                      {area.name}
                    </option>
                  ))}
                </select>
              </Field>

              <Field label={t("articles.page.fields.category")}>
                <select
                  name="category"
                  value={selectedCategory ?? ""}
                  onChange={(event) => setSelectedCategory(event.target.value || null)}
                >
                  <option value="">{t("articles.page.noCategory")}</option>
                  {categories.map((category) => <option key={category.uuid} value={category.uuid}>{getCategoryLabel(category.name)}</option>)}
                </select>
              </Field>

              <Field label={t("articles.page.fields.shelf")}>
                <select
                  name="shelf"
                  value={selectedShelf ?? ""}
                  onChange={(event) => setSelectedShelf(event.target.value || null)}
                >
                  <option value="">{t("articles.page.noShelf")}</option>
                  {relevantShelves.map((shelf) => (
                    <option key={shelf.uuid} value={shelf.uuid}>
                      {shelf.name}
                    </option>
                  ))}
                </select>
              </Field>

              <Field label={t("articles.page.fields.box")}>
                <select
                  name="box"
                  value={selectedBox ?? ""}
                  onChange={(event) => setSelectedBox(event.target.value || null)}
                >
                  <option value="">{t("articles.page.noBox")}</option>
                  {getBoxOptions(relevantBoxes).map(({ box, label }) => (
                    <option key={box.uuid} value={box.uuid}>
                      {label}
                    </option>
                  ))}
                </select>
              </Field>
              
              <Field label={
                <span className="inline-flex items-center gap-1">
                  {t("articles.page.fields.identifier")}
                  <Popover>
                    <PopoverTrigger render={<Button variant="ghost" size="icon-xs" aria-label={t("articles.page.fields.identifierHelpLabel")} />}>
                      <Info />
                    </PopoverTrigger>
                    <PopoverContent align="start">
                      <PopoverDescription>{t("articles.page.fields.identifierHelp")}</PopoverDescription>
                      <PopoverDescription>{t("manageCodes.identifierPrintedHint")}</PopoverDescription>
                    </PopoverContent>
                  </Popover>
                </span>
              }>
                <input name="identifier" maxLength={30} defaultValue={article.identifier} />
              </Field>
            </div>

          </div>

          {/* Additional Details */}
          <div className="grid gap-5 rounded-xl border p-4 sm:p-5">
            <Field label={t("articles.page.fields.description")}>
              <textarea name="description" rows={5} defaultValue={article.description ?? ""} />
            </Field>

            <BarcodeListField
              value={barcodes}
              onChange={(next) => { setBarcodes(next); setUnsavedChanges(true) }}
            />
            <TagSelector
              tags={tags}
              value={selectedTags}
              label={
                <span className="inline-flex items-center gap-2">
                  <Tags className="size-4" />
                  {t("inventoryTags.label")}
                </span>
              }
              onChange={(value) => {
                setSelectedTags(value)
                setUnsavedChanges(true)
              }}
            />

            {globalFields.length > 0 && (
              <div className="grid gap-2">
                <h2 className="text-sm font-semibold">{t("articles.page.globalFields")}</h2>
                <div className="flex flex-nowrap gap-2 overflow-x-auto pb-1">
                  {availableGlobalFields.map((field) => (
                    <Button
                      key={field.uuid}
                      type="button"
                      variant="outline"
                      size="xs"
                      className="rounded-full px-4 py-4"
                      aria-label={t("articles.page.addGlobalField", { field: getFieldLabel(field) })}
                      onClick={() => {
                        setSelectedGlobalFieldIds((current) => new Set(current).add(field.uuid))
                        setRemovedGlobalFieldIds((current) => {
                          const next = new Set(current)
                          next.delete(field.uuid)
                          return next
                        })
                        setUnsavedChanges(true)
                      }}
                    >
                      <Plus className="size-3" />
                      {getFieldLabel(field)}
                    </Button>
                  ))}
                </div>
              </div>
            )}

            {articleFields.length > 0 && (
              <>
                <CategoryFields
                  fields={shownCategoryFields}
                  values={article.field_values}
                />
                <CategoryFields
                  fields={shownGlobalFields}
                  values={article.field_values}
                  onRemoveField={(field) => {
                    setSelectedGlobalFieldIds((current) => {
                      const next = new Set(current)
                      next.delete(field.uuid)
                      return next
                    })
                    setRemovedGlobalFieldIds((current) => new Set(current).add(field.uuid))
                    setUnsavedChanges(true)
                  }}
                />
              </>
            )}
          </div>

        </form>

        <ArticlePhotos key={article.uuid} entry={article.uuid} name={article.name} />

        <section className="mt-8 grid gap-4 rounded-xl border bg-muted/15 p-4 sm:p-5" aria-labelledby="article-attachments-heading">
          <div className="flex items-center justify-between gap-3 border-t pt-4">
            <h2 id="article-attachments-heading" className="flex items-center gap-2 text-sm font-semibold"><Paperclip className="size-4" />{t("articles.page.attachments.title")}</h2>
            <label htmlFor={attachmentInputId} className="inline-flex h-8 cursor-pointer items-center gap-2 rounded-lg bg-secondary px-3 text-sm font-medium text-secondary-foreground hover:bg-secondary/80">
              <Upload className="size-4" />{attachmentBusy ? t("articles.page.attachments.uploading") : t("articles.page.attachments.add")}
            </label>
            <input id={attachmentInputId} type="file" accept=".pdf,.doc,.docx,.odt,.txt,.rtf,.xls,.xlsx,.csv,.ppt,.pptx,.zip" onChange={(event) => void uploadAttachment(event)} className="sr-only" disabled={attachmentBusy} />
          </div>
          {fileAttachments.length === 0 ? <p className="text-sm text-muted-foreground">{t("articles.page.attachments.empty")}</p> : (
            <ul className="grid gap-2">
              {fileAttachments.map((attachment) => (
                <li key={attachment.id} className="flex min-w-0 items-center gap-3 rounded-lg border bg-background p-3">
                  <FileText className="size-5 shrink-0 text-muted-foreground" />
                  <span className="min-w-0 flex-1 truncate text-sm">{attachment.original_name}<span className="ml-2 text-xs text-muted-foreground">{(attachment.size / 1024).toFixed(0)} KB</span></span>
                  <a className="rounded-md p-2 text-muted-foreground hover:bg-muted hover:text-foreground" href={getMediaUrl(attachment.url) ?? undefined} download aria-label={t("articles.page.attachments.download", { name: attachment.original_name })}><Download className="size-4" /></a>
                  <button type="button" className="rounded-md p-2 text-muted-foreground hover:bg-destructive/10 hover:text-destructive" onClick={() => void deleteAttachment(attachment)} aria-label={t("articles.page.attachments.remove", { name: attachment.original_name })}><Trash2 className="size-4" /></button>
                </li>
              ))}
            </ul>
          )}
          <div className="flex items-center justify-between gap-3 border-t pt-4">
            <h3 className="text-sm font-semibold">{t("articles.page.attachments.images")}</h3>
            <label htmlFor={imageInputId} className="inline-flex h-8 cursor-pointer items-center rounded-lg border px-3 text-sm font-medium hover:bg-muted">
              {t("articles.page.attachments.addImages")}
            </label>
            <input id={imageInputId} type="file" accept=".jpg,.jpeg,.png" multiple onChange={(event) => void uploadImages(event)} className="sr-only" disabled={attachmentBusy} />
          </div>
          {imageAttachments.length > 0 && <ArticleImageGallery images={imageAttachments} onRemove={(attachment) => void deleteAttachment(attachment)} />}
        </section>
        {pieces && (
          // While the form is saved, a piece could change the stock and the form would overwrite it.
          <fieldset disabled={saving} className="min-w-0">
            <ArticlePieces
              article={article.uuid}
              quantity={article.quantity}
              state={pieces}
              highlighted={searchParams.get("piece")}
              getFieldNumber={typedSerialNumber}
              getUnsavedQuantity={unsavedQuantity}
              onBeforeFirst={storeTypedSerialNumber}
              onChange={changePieces}
            />
          </fieldset>
        )}
        {goneQuestion && pieces && (
          <GonePiecesDialog
            {...goneQuestion}
            pieces={piecesInStock(pieces)}
            onCancel={() => setGoneQuestion(null)}
            onConfirm={(gone) => {
              setGoneQuestion(null)
              if (formRef.current) void saveArticle(formRef.current, gone)
            }}
          />
        )}
        <Slot name="entry-details" entryUuid={article.uuid} entryType="article" className="mt-8" />
        <EntryHistoryCard entryUuid={article.uuid} createdAt={article.created_at} updatedAt={article.updated_at} className="mt-4" />
      </div>
      <SaveBar form="article-details-form" saving={saving} error={error}>
        {saving ? t("articles.page.saving") : t("articles.page.saveChanges")}
      </SaveBar>
    </section>
  );
}

function Field({ label, children }: { label: React.ReactNode; children: React.ReactNode }) { 
  return (
    <label className="grid gap-1.5 text-sm font-medium">
      {label}
      <span className="[&_input]:h-10 [&_input]:w-full [&_input]:rounded-lg [&_input]:border [&_input]:bg-background [&_input]:px-3 [&_select]:h-10 [&_select]:w-full [&_select]:rounded-lg [&_select]:border [&_select]:bg-background [&_select]:px-3 [&_textarea]:w-full [&_textarea]:rounded-lg [&_textarea]:border [&_textarea]:bg-background [&_textarea]:p-3">
        {children}
      </span>
    </label>
  );
}
