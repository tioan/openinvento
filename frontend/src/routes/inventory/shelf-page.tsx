import { useCallback, useEffect, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { useNavigate, useParams } from "react-router"
import BackLink from "@/components/back-link"
import { askConfirm } from "@/components/confirm/confirm"
import { ArticleCard, BoxCard } from "@/components/inventory/shared/entity-cards"
import { CopyNotice } from "@/components/inventory/shared/copy-notice"
import { DuplicateDialog } from "@/components/inventory/shared/duplicate-dialog"
import { EntryActionBar, EntryListHeader } from "@/components/inventory/shared/entry-action-bar"
import { EntryAttachments } from "@/components/inventory/shared/entry-attachments"
import { EntryFields } from "@/components/inventory/shared/entry-fields"
import { EntryHistoryCard } from "@/components/inventory/shared/entry-history"
import { EntryListFilter } from "@/components/inventory/shared/EntryListFilter"
import { EntryPhotos } from "@/components/inventory/shared/entry-photos"
import { LabelFromBatch } from "@/components/inventory/codes/label-from-batch"
import { EntrySelection } from "@/components/inventory/shared/EntrySelection"
import { FloatingCreateButton } from "@/components/inventory/shared/FloatingCreateButton"
import { InventoryDraggable, InventoryDropTarget } from "@/components/inventory/shared/inventory-dnd"
import { InventoryModal } from "@/components/inventory/shared/inventory-modal"
import { SaveAsTemplateDialog } from "@/components/inventory/shared/save-as-template-dialog"
import { PrintContentsDialog } from "@/components/inventory/codes/PrintContentsDialog"
import { InventoryViewToggle } from "@/components/inventory/shared/view-mode"
import { useEntryListFilter, withAncestors } from "@/hooks/use-entry-list-filter"
import { entryListClass, useInventoryViewMode } from "@/hooks/use-inventory-view-mode"
import Slot from "@/slots/Slot"
import { inventoryApi, type Area, type Article, type Box, type Shelf } from "@/utils/api/inventory"
import { getBoxSummary } from "@/utils/boxes"
import { deleteOrConfirm } from "@/utils/delete-in-use"
import { getAreaOptions } from "@/utils/areas"
import { changedOnly } from "@/utils/form-changes"

// The server decides whether the stock is low (field low_stock), the same rule as for the notifications.
function getLowStockBadge(article: Article, label: string) {
  return article.low_stock ? label : undefined
}

// A new shelf starts empty, like the pages of a box and an area. Otherwise a late answer for the shelf before would
// show that one here, and "Delete copy" would delete the original.
export default function ShelfPage() {
  const { shelfId } = useParams()
  return <ShelfContents key={shelfId} shelfId={shelfId} />
}

function ShelfContents({ shelfId }: { shelfId?: string }) {
  const navigate = useNavigate()
  const { t } = useTranslation()
  const { viewMode, setViewMode } = useInventoryViewMode()
  const [shelf, setShelf] = useState<Shelf | null>(null)
  const [areas, setAreas] = useState<Area[]>([])
  const [boxes, setBoxes] = useState<Box[]>([])
  const [articles, setArticles] = useState<Article[]>([])
  const [error, setError] = useState("")
  const [editOpen, setEditOpen] = useState(false)
  const [printOpen, setPrintOpen] = useState(false)
  const [duplicateOpen, setDuplicateOpen] = useState(false)
  const [templateOpen, setTemplateOpen] = useState(false)
  const [saving, setSaving] = useState(false)
  // While the list is filtered, the boxes of what was found stay, to show where it is.
  const contents = [...boxes, ...articles]
  const listFilter = useEntryListFilter(contents)
  const shown = withAncestors(contents, listFilter.found)
  const shownBoxes = boxes.filter(({ uuid }) => shown.has(uuid))
  const shownArticles = articles.filter(({ uuid }) => shown.has(uuid))

  // As on the page of a box, state is set only when the requests settle.
  const load = useCallback(() => {
    if (!shelfId) return Promise.resolve()
    return Promise.all([
      inventoryApi.getEntry<Shelf>(shelfId),
      inventoryApi.listEntries({ within: shelfId }),
      inventoryApi.listAreas(),
    ]).then(([nextShelf, entries, allAreas]) => {
      setError(nextShelf ? "" : t("shelves.errors.load"))
      setShelf(nextShelf)
      setBoxes(entries.filter((entry) => entry.type === "box") as Box[])
      setArticles(entries.filter((entry) => entry.type === "article") as Article[])
      setAreas(allAreas)
    }, (reason: unknown) => {
      setError(reason instanceof Error ? reason.message : t("shelves.errors.load"))
    })
  }, [shelfId, t])

  useEffect(() => {
    void load()
    window.addEventListener("openinvento:inventory-moved", load)
    return () => window.removeEventListener("openinvento:inventory-moved", load)
  }, [load])

  async function update(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!shelf) return
    const form = new FormData(event.currentTarget)
    const name = form.get("name")?.toString().trim()
    const area = form.get("area")?.toString()
    if (!name || !area) return
    setSaving(true)
    setError("")
    try {
      await inventoryApi.update<Shelf>("shelves", shelf.uuid, changedOnly({ name, area }, shelf))
      setEditOpen(false)
      window.dispatchEvent(new Event("openinvento:inventory-moved"))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("shelves.errors.edit"))
    } finally {
      setSaving(false)
    }
  }

  async function remove(article: Article) {
    if (!await askConfirm({
      title: t("areas.detail.deleteQuestion.titleArticle"),
      text: t("areas.detail.deleteQuestion.text", { name: article.name }),
      action: t("actions.delete"),
      destructive: true,
    })) return
    try {
      if (!await deleteOrConfirm((confirmed) => inventoryApi.remove("articles", article.uuid, confirmed))) return
      window.dispatchEvent(new Event("openinvento:inventory-moved"))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("areas.detail.errors.delete"))
    }
  }

  async function removeShelf() {
    if (!shelf || !await askConfirm({
      title: t("areas.detail.deleteShelf"),
      text: t("navActions.confirmDelete", { name: shelf.name }),
      action: t("actions.delete"),
      destructive: true,
    })) return
    try {
      if (!await deleteOrConfirm((confirmed) => inventoryApi.remove("shelves", shelf.uuid, confirmed))) return
      await navigate(`/app/areas/${shelf.area}`, { replace: true })
      window.dispatchEvent(new Event("openinvento:inventory-moved"))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("navActions.errors.delete"))
    }
  }

  if (!shelf && !error) return <p className="text-muted-foreground">{t("shelves.loading")}</p>

  const directBoxes = shownBoxes.filter((box) => box.parent === shelf?.uuid)
  const directArticles = shownArticles.filter((article) => article.parent === shelf?.uuid)

  return (
    <section className="w-full">
      <BackLink to={shelf ? `/app/areas/${shelf.area}` : "/app/areas"} label={t("boxes.backToArea")} />
      {error && <p role="alert" className="mb-4 rounded-lg bg-destructive/10 p-3 text-sm text-destructive">{error}</p>}
      {shelf && <>
        <EntryListHeader
          actions={
            <EntryActionBar
              entry={shelf}
              edit={{ label: t("shelves.edit"), onSelect: () => setEditOpen(true) }}
              onPrintContents={() => setPrintOpen(true)}
              onDuplicate={() => setDuplicateOpen(true)}
              onSaveAsTemplate={() => setTemplateOpen(true)}
              onDelete={() => void removeShelf()}
            />
          }
          view={<InventoryViewToggle viewMode={viewMode} setViewMode={setViewMode} />}
        >
          <h1 className="text-3xl font-semibold tracking-tight">{shelf.name}</h1>
          <p className="mt-2 text-muted-foreground">{[
            t("areas.detail.summaryArticles", { count: articles.length }),
            t("areas.detail.summaryBoxes", { count: boxes.length }),
          ].join(" · ")}</p>
        </EntryListHeader>
        <CopyNotice entry={shelf} />
        <EntryListFilter state={listFilter} />
        <EntrySelection key={shelf.uuid} entries={[...directBoxes, ...directArticles]} matching={listFilter.found}>
        {directBoxes.length + directArticles.length === 0 ? (
          <p className="rounded-2xl border border-dashed bg-muted/20 p-8 text-center text-sm text-muted-foreground">{t(contents.length === 0 ? "areas.detail.nothingStored" : "search.empty")}</p>
        ) : (
          <div className={entryListClass(viewMode)}>
            {directBoxes.map((box) => (
              <InventoryDraggable key={box.uuid} item={{ kind: "box", id: box.uuid }}>
                <InventoryDropTarget target={{ kind: "box", id: box.uuid }}>
                  <BoxCard uuid={box.uuid} viewMode={viewMode} name={box.name} image={box.image}
                    subtitle={getBoxSummary(t, box.uuid, shownBoxes, shownArticles)}
                    onOpen={() => navigate(`/app/boxes/${box.uuid}`)}
                    onRename={() => navigate(`/app/boxes/${box.uuid}`)}
                  />
                </InventoryDropTarget>
              </InventoryDraggable>
            ))}
            {directArticles.map((article) => (
              <InventoryDraggable key={article.uuid} item={{ kind: "article", id: article.uuid }}>
                <ArticleCard uuid={article.uuid} viewMode={viewMode} name={article.name} articleIcon={article.icon} articleImage={article.image}
                  subtitle={t("areas.detail.inStock", { count: article.quantity })}
                  badge={getLowStockBadge(article, t("areas.detail.lowStock"))}
                  onOpen={() => navigate(`/app/articles/${article.uuid}`)}
                  onRename={() => navigate(`/app/articles/${article.uuid}`)}
                  onDelete={() => void remove(article)}
                />
              </InventoryDraggable>
            ))}
          </div>
        )}
        </EntrySelection>
        <div className="mt-8 grid gap-4">
          <EntryFields key={`fields-${shelf.uuid}`} entry={shelf.uuid} />
          <EntryPhotos key={`photos-${shelf.uuid}`} entry={shelf.uuid} name={shelf.name} main={shelf.image} onMainChange={(image) => setShelf((current) => current && { ...current, image })} />
          <EntryAttachments key={`attachments-${shelf.uuid}`} entry={shelf.uuid} />
          <LabelFromBatch key={`label-${shelf.uuid}`} entry={shelf} onDetached={(change) => setShelf((current) => current && { ...current, ...change })} />
        </div>
        <Slot name="entry-details" entryUuid={shelf.uuid} entryType="shelf" className="mt-8" />
        <EntryHistoryCard entryUuid={shelf.uuid} createdAt={shelf.created_at} updatedAt={shelf.updated_at} className="mt-4" />
        {!editOpen && !printOpen && !duplicateOpen && !templateOpen && <FloatingCreateButton areaId={shelf.area} articleTo={`/app/areas/${shelf.area}/articles/new?shelf=${shelf.uuid}`} desktopOnly />}
        <InventoryModal title={t("shelves.edit")} open={editOpen} submitting={saving} onClose={() => setEditOpen(false)} onSubmit={update}>
          <label className="grid gap-1.5 text-sm font-medium">
            {t("areas.detail.fields.name")}
            <input autoFocus name="name" defaultValue={shelf.name} required className="h-10 rounded-lg border bg-background px-3 font-normal" />
          </label>
          <label className="grid gap-1.5 text-sm font-medium">
            {t("areas.detail.fields.area")}
            <select name="area" defaultValue={shelf.area} className="h-10 min-w-0 rounded-lg border bg-background px-3 font-normal">
              {getAreaOptions(areas).map(({ area, label }) => <option key={area.uuid} value={area.uuid}>{label}</option>)}
            </select>
          </label>
        </InventoryModal>
        <DuplicateDialog entry={duplicateOpen ? shelf : null} onClose={() => setDuplicateOpen(false)} />
        <SaveAsTemplateDialog entry={templateOpen ? shelf : null} onClose={() => setTemplateOpen(false)} />
        <PrintContentsDialog container={printOpen ? shelf : null} onClose={() => setPrintOpen(false)} />
      </>}
    </section>
  )
}
