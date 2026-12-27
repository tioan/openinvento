import { useCallback, useEffect, useEffectEvent, useLayoutEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react"
import { Archive, ArrowLeft, ChevronDown, Copy, Info, LayoutTemplate, Plus, Tags } from "lucide-react"
import { Link, useBlocker, useLocation, useNavigate, useParams, useSearchParams } from "react-router"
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
import { EntryAttachments } from "@/components/inventory/entry-attachments"
import { EntryPhotos } from "@/components/inventory/entry-photos"
import { inventoryApi, type Area, type Article, type ArticleCategory, type CategoryField, type Box, type Shelf } from "@/utils/api/inventory"
import { fieldInputName, isFieldValueChanged, readFieldValue } from "@/utils/field-values"
import { changedLocation, changedOnly, changedTags } from "@/utils/form-changes"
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
import { EntryStatusDialog, StatusNotice } from "@/components/inventory/entry-status"
import { ArticleFacts } from "@/components/inventory/article-facts"
import { DuplicateDialog } from "@/components/inventory/duplicate-dialog"
import { SaveAsTemplateDialog } from "@/components/inventory/save-as-template-dialog"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { GonePiecesDialog } from "@/components/inventory/gone-pieces-dialog"
import { pieceErrorMessage, piecesInStock, SERIAL_NUMBER_KEY } from "@/utils/pieces"
import { getBoxOptions } from "@/utils/boxes"
import { useCan } from "@/hooks/use-can"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import { deleteOrConfirm } from "@/utils/delete-in-use"
import { getAreaOptions } from "@/utils/areas"

// A link can lead from one article to another. The key starts over then, because the form keeps its values otherwise.
export default function ArticlePage() {
  const { articleId } = useParams()
  return <ArticleDetails key={articleId} articleId={articleId} />
}

function ArticleDetails({ articleId }: { articleId: string | undefined }) {
  const [searchParams] = useSearchParams()
  const navigate = useNavigate()
  // Set when this article was just created as a copy of another one.
  const duplicatedFrom = (useLocation().state as { duplicatedFrom?: string } | null)?.duplicatedFrom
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
  // Scaling down a photo takes a moment. Saving meanwhile would leave it out.
  const [preparingPhoto, setPreparingPhoto] = useState(false)
  const [duplicateOpen, setDuplicateOpen] = useState(false)
  const [statusOpen, setStatusOpen] = useState(false)
  // Loads the page again, because an article that is active again can have another place.
  const [loads, setLoads] = useState(0)
  const [templateOpen, setTemplateOpen] = useState(false)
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
  const [pieces, setPieces] = useState<PiecesState | null>(null)
  // Set while the page asks which pieces are gone, before it saves a lower quantity.
  const [goneQuestion, setGoneQuestion] = useState<{ quantity: number; count: number; unrecorded: number } | null>(null)
  const formRef = useRef<HTMLFormElement>(null)
  const typedQuantity = useRef<string | null>(null)
  const { selectedInventory } = useSelectedInventory()
  const canEdit = useCan("edit")
  const canDelete = useCan("delete")
  const [changed, setUnsavedChanges] = useState(false)
  // The form goes away with the role, and what was typed can't be saved then.
  const unsavedChanges = changed && canEdit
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
  // is always another page, which unmounts this one, so pendingNavigation needs no reset.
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
      // Load the pieces last: if this fails, the form still holds the article's location and category,
      // so saving another change doesn't clear them.
      if (fetchedArticle) setPieces(await inventoryApi.getPieces(fetchedArticle.uuid))
    }
    catch (reason) {
      setError(reason instanceof Error ? reason.message : translate("articles.page.errors.load")) } })()
    }, [articleId, loads])
  
  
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
    const text = (key: string) => form.get(key)?.toString() || ""
    setSaving(true); setError("")
    try {
      const fieldValues = articleFields.flatMap((field) => {
        const stored = article.field_values.find((fieldValue) => fieldValue.field === field.uuid)
        // The fields of a category are always there, so an empty one says nothing. A global one was added by hand.
        const before = stored ?? (field.category ? { field: field.uuid, key: field.key, value: null, notify_on_date: false } : undefined)
        return readFieldValue(formElement, field, stored).filter((fieldValue) => isFieldValueChanged(fieldValue, before))
      })
      const barcodeList = barcodesPayload(barcodes)
      const changes = {
        ...changedOnly({
          name: text("name").trim(),
          identifier: text("identifier").trim(),
          description: text("description"),
          quantity: Number(text("quantity")),
          stock_tracking: stockTracking,
          category: selectedCategory,
          icon: selectedIcon,
        }, article),
        ...changedLocation({ area: selectedArea, shelf: selectedShelf, box: selectedBox }, article),
        ...changedTags(selectedTags, article.tag_details),
        ...(barcodeList !== barcodesPayload(toBarcodeDrafts(article.barcodes)) && { barcodes_input: barcodeList }),
        ...(fieldValues.length > 0 && { field_values: fieldValues }),
        ...(removedGlobalFieldIds.size > 0 && { field_values_remove_input: [...removedGlobalFieldIds] }),
      }
      const payload = new FormData()
      for (const [key, value] of Object.entries(changes)) {
        payload.append(key, typeof value === "string" ? value : value === null ? "" : JSON.stringify(value))
      }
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
  // A field of the category and a global one can both be for the serial number, so it is the one with the stored number.
  function typedSerialNumber() {
    const stored = pieces?.field_serial_number ?? ""
    const shown = [...categoryFields, ...globalFields]
      .filter((field) => field.key === SERIAL_NUMBER_KEY)
      .map((field) => ({
        number: typed(fieldInputName(field)),
        stored: String(article?.field_values.find((value) => value.field === field.uuid)?.value ?? "").trim(),
      }))
      .filter(({ number }) => number !== null)
    const field = shown.find((candidate) => candidate.stored === stored) ?? (stored ? undefined : shown[0])
    return field?.number ?? stored
  }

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
    setPreparingPhoto(true)
    try {
      const compressed = await compressArticleImage(file)
      setImage(compressed)
      setImagePreview(URL.createObjectURL(compressed))
      setImageChanged(true)
      setError("")
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("imageUpload.processError"))
      event.target.value = ""
    } finally {
      setPreparingPhoto(false)
    }
  }

  function removeImage() {
    setImage(null)
    setImagePreview(null)
    setImageChanged(true)
    setUnsavedChanges(true)
  }

  // Copies and templates are made from the saved article, and the blocker would keep us from opening a copy.
  // Another status loads the page again.
  function isSaved() {
    if (unsavedChanges) setError(t("articles.page.errors.unsavedChanges"))
    return !unsavedChanges
  }

  function copySaved(open: () => void) {
    if (isSaved()) open()
  }

  async function remove() {
    if (!article || !window.confirm(t("articles.page.confirmDelete", { name: article.name }))) return;
    try {
      if (!await deleteOrConfirm((confirmed) => inventoryApi.remove("articles", article.uuid, confirmed))) return
      window.dispatchEvent(new Event("openinvento:inventory-moved"))
      removeFavorite(`article:${article.uuid}`); 
      setUnsavedChanges(false)
      if (duplicatedFrom) setPendingNavigation(`/app/articles/${duplicatedFrom}`)
      else setPendingNavigation(article.area ? `/app/areas/${article.area}` : "/app/areas")
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("articles.page.errors.delete")) 
    } 
  }


  // The role comes with the inventories. Until then it isn't clear whether to show the form.
  if (!article || !selectedInventory) return <section><Link to="/app/areas" className="inline-flex items-center gap-1 text-sm text-muted-foreground"><ArrowLeft className="size-4" /> {t("articles.page.areas")}</Link><p className="mt-6 text-muted-foreground">{error || t("articles.page.loading")}</p></section>
  
  /** Where the article is, if that is archived: the lists of places leave it out, and the field would say that there is none. */
  const hiddenPlace = (chosen: string | null, places: { uuid: string }[]) =>
    chosen && !places.some(({ uuid }) => uuid === chosen) && <option value={chosen}>{t("entryStatus.archivedPlace")}</option>
  const relevantShelves = shelves.filter((shelf) => !selectedArea || shelf.area === selectedArea)
  const relevantBoxes = boxes.filter((box) => !selectedArea || box.area === selectedArea)
  // With pieces, the serial numbers are only there. A value can come back with an earlier category, though.
  const isShown = (field: CategoryField) =>
    field.key !== SERIAL_NUMBER_KEY || !pieces?.pieces.length || pieces.field_serial_number !== null
  const shownCategoryFields = categoryFields.filter((field) => field.category === selectedCategory && isShown(field))
  const shownGlobalFields = globalFields.filter((field) => selectedGlobalFieldIds.has(field.uuid) && isShown(field))
  const articleFields = [...shownCategoryFields, ...shownGlobalFields]
  const availableGlobalFields = globalFields.filter((field) => !selectedGlobalFieldIds.has(field.uuid) && isShown(field))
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
          
          {(canDelete || canEdit) && <div className="flex flex-wrap gap-2 sm:shrink-0">
            {canEdit && <Slot name="print-actions" entryUuids={[article.uuid]} inventoryUuid={article.inventory} className="contents" />}
            {canDelete && <Button className="flex-1 sm:flex-none px-4 py-4" variant="destructive" onClick={() => void remove()}>
              {t(duplicatedFrom ? "articles.page.deleteCopy" : "articles.page.delete")}
            </Button>}
            {canEdit && <div className="flex flex-1 sm:flex-none">
              <Button className="flex-1 rounded-r-none px-4 py-4" variant="outline" onClick={() => copySaved(() => setDuplicateOpen(true))}>
                <Copy /> {t("articles.page.duplicate")}
              </Button>
              <DropdownMenu>
                <DropdownMenuTrigger render={<Button className="-ml-px rounded-l-none px-2 py-4" variant="outline" aria-label={t("articles.page.moreActions")} />}>
                  <ChevronDown />
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-auto">
                  <DropdownMenuItem onClick={() => copySaved(() => setTemplateOpen(true))}>
                    <LayoutTemplate /> {t("templates.saveAs")}
                  </DropdownMenuItem>
                  <DropdownMenuItem onClick={() => copySaved(() => setStatusOpen(true))}>
                    <Archive /> {t("entryStatus.change")}
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </div>}
          </div>}
        </div>

        {duplicatedFrom && (
          <p role="status" className="mb-4 rounded-lg bg-muted p-3 text-sm">
            {t(canDelete ? "articles.page.copyHint" : "articles.page.copyHintKeep")}
          </p>
        )}

        <StatusNotice entry={article} onOpen={isSaved} onChanged={() => setLoads((number) => number + 1)} />
        {statusOpen && <EntryStatusDialog entry={article.uuid} onClose={(changed) => { setStatusOpen(false); if (changed) setLoads((number) => number + 1) }} />}

        {!canEdit && (
          <ArticleFacts
            article={article}
            area={getAreaOptions(areas).find((option) => option.area.uuid === article.area)?.label}
            shelf={shelves.find(({ uuid }) => uuid === article.shelf)?.name}
            boxes={boxes}
            category={categories.find(({ uuid }) => uuid === article.category)?.name}
            fields={[...categoryFields, ...globalFields].filter(isShown)}
          />
        )}
        {canEdit && <form ref={formRef} id="article-details-form" className="flex flex-col gap-6" onChange={() => setUnsavedChanges(true)} onSubmit={save}>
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
                  {hiddenPlace(selectedArea, areas)}
                  {getAreaOptions(areas).map(({ area, label }) => (
                    <option key={area.uuid} value={area.uuid}>
                      {label}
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
                  {hiddenPlace(selectedShelf, shelves)}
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
                  {hiddenPlace(selectedBox, boxes)}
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

        </form>}

        <div className="mt-8 grid gap-4">
          <EntryPhotos
            key={`photos-${article.uuid}`}
            entry={article.uuid}
            name={article.name}
            onMainChange={(main) => {
              setArticle((current) => current && { ...current, image: main })
              // A change to the image that isn't saved yet would replace or delete the photo that was just chosen.
              setImage(null)
              setImagePreview(null)
              setImageChanged(false)
            }}
          />
          <EntryAttachments key={`attachments-${article.uuid}`} entry={article.uuid} />
        </div>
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
        <DuplicateDialog entry={duplicateOpen ? article : null} onClose={() => setDuplicateOpen(false)} />
        <SaveAsTemplateDialog entry={templateOpen ? article : null} onClose={() => setTemplateOpen(false)} />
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
      {canEdit ? (
        <SaveBar form="article-details-form" saving={saving || preparingPhoto} error={error}>
          {saving ? t("articles.page.saving") : t("articles.page.saveChanges")}
        </SaveBar>
      ) : error && <p role="alert" className="mt-4 rounded-lg bg-destructive/10 p-3 text-sm text-destructive">{error}</p>}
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
