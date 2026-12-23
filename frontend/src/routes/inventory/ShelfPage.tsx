import { useCallback, useEffect, useState, type FormEvent } from "react"
import { ArrowLeft, Pencil } from "lucide-react"
import { useTranslation } from "react-i18next"
import { Link, useNavigate, useParams } from "react-router"
import { ArticleCard, BoxCard } from "@/components/inventory/entity-cards"
import { EntryAttachments } from "@/components/inventory/entry-attachments"
import { EntryFields } from "@/components/inventory/entry-fields"
import { EntryPhotos } from "@/components/inventory/entry-photos"
import { FloatingCreateButton } from "@/components/inventory/FloatingCreateButton"
import { InventoryDraggable, InventoryDropTarget } from "@/components/inventory/inventory-dnd"
import { InventoryModal } from "@/components/inventory/inventory-modal"
import { InventoryViewToggle } from "@/components/inventory/view-mode"
import { Button } from "@/components/ui/button"
import { useInventoryViewMode } from "@/hooks/use-inventory-view-mode"
import Slot from "@/slots/Slot"
import { inventoryApi, type Area, type Article, type Box, type Shelf } from "@/utils/api/inventory"

function getLowStockBadge(article: Article, label: string) {
  const minimumQuantity = article.field_values.find((field) => field.key === "minimum_quantity")?.value
  return article.stock_tracking && typeof minimumQuantity === "number" && article.quantity <= minimumQuantity
    ? label
    : undefined
}

export default function ShelfPage() {
  const { shelfId } = useParams()
  const navigate = useNavigate()
  const { t } = useTranslation()
  const { viewMode, setViewMode } = useInventoryViewMode()
  const [shelf, setShelf] = useState<Shelf | null>(null)
  const [areas, setAreas] = useState<Area[]>([])
  const [boxes, setBoxes] = useState<Box[]>([])
  const [articles, setArticles] = useState<Article[]>([])
  const [error, setError] = useState("")
  const [editOpen, setEditOpen] = useState(false)
  const [saving, setSaving] = useState(false)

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
      await inventoryApi.update<Shelf>("shelves", shelf.uuid, { name, area })
      setEditOpen(false)
      window.dispatchEvent(new Event("openinvento:inventory-moved"))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("shelves.errors.edit"))
    } finally {
      setSaving(false)
    }
  }

  async function remove(article: Article) {
    if (!window.confirm(t("areas.detail.confirmDelete", { name: article.name }))) return
    try {
      await inventoryApi.remove("articles", article.uuid)
      window.dispatchEvent(new Event("openinvento:inventory-moved"))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("areas.detail.errors.delete"))
    }
  }

  if (!shelf && !error) return <p className="text-muted-foreground">{t("shelves.loading")}</p>

  const directBoxes = boxes.filter((box) => box.parent === shelf?.uuid)
  const directArticles = articles.filter((article) => article.parent === shelf?.uuid)

  return (
    <section className="w-full">
      <Link to={shelf ? `/app/areas/${shelf.area}` : "/app/areas"} className="mb-5 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="size-4" />
        {t("boxes.backToArea")}
      </Link>
      {error && <p role="alert" className="mb-4 rounded-lg bg-destructive/10 p-3 text-sm text-destructive">{error}</p>}
      {shelf && <>
        <div className="mb-8 flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <h1 className="text-3xl font-semibold tracking-tight break-words">{shelf.name}</h1>
            <p className="mt-2 text-muted-foreground">{[
              t("areas.detail.summaryArticles", { count: articles.length }),
              t("areas.detail.summaryBoxes", { count: boxes.length }),
            ].join(" · ")}</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <InventoryViewToggle viewMode={viewMode} setViewMode={setViewMode} />
            <Button variant="outline" onClick={() => setEditOpen(true)}><Pencil />{t("shelves.edit")}</Button>
          </div>
        </div>
        {directBoxes.length + directArticles.length === 0 ? (
          <p className="rounded-2xl border border-dashed bg-muted/20 p-8 text-center text-sm text-muted-foreground">{t("areas.detail.nothingStored")}</p>
        ) : (
          <div className={viewMode === "list" ? "flex flex-col gap-2" : "grid gap-3 sm:grid-cols-2 lg:grid-cols-4 2xl:grid-cols-6"}>
            {directBoxes.map((box) => (
              <InventoryDraggable key={box.uuid} item={{ kind: "box", id: box.uuid }}>
                <InventoryDropTarget target={{ kind: "box", id: box.uuid }}>
                  <BoxCard viewMode={viewMode} name={box.name} image={box.image}
                    subtitle={t("areas.detail.articleCount", { count: articles.filter((article) => article.box === box.uuid).length })}
                    onOpen={() => navigate(`/app/boxes/${box.uuid}`)}
                    onRename={() => navigate(`/app/boxes/${box.uuid}`)}
                  />
                </InventoryDropTarget>
              </InventoryDraggable>
            ))}
            {directArticles.map((article) => (
              <InventoryDraggable key={article.uuid} item={{ kind: "article", id: article.uuid }}>
                <ArticleCard viewMode={viewMode} name={article.name} articleIcon={article.icon} articleImage={article.image}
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
        <div className="mt-8 grid gap-4">
          <EntryFields key={`fields-${shelf.uuid}`} entry={shelf.uuid} />
          <EntryPhotos key={`photos-${shelf.uuid}`} entry={shelf.uuid} name={shelf.name} main={shelf.image} onMainChange={(image) => setShelf((current) => current && { ...current, image })} />
          <EntryAttachments key={`attachments-${shelf.uuid}`} entry={shelf.uuid} />
        </div>
        <Slot name="entry-details" entryUuid={shelf.uuid} entryType="shelf" className="mt-8" />
        {!editOpen && <FloatingCreateButton areaId={shelf.area} articleTo={`/app/areas/${shelf.area}/articles/new?shelf=${shelf.uuid}`} />}
        <InventoryModal title={t("shelves.edit")} open={editOpen} submitting={saving} onClose={() => setEditOpen(false)} onSubmit={update}>
          <label className="grid gap-1.5 text-sm font-medium">
            {t("areas.detail.fields.name")}
            <input autoFocus name="name" defaultValue={shelf.name} required className="h-10 rounded-lg border bg-background px-3 font-normal" />
          </label>
          <label className="grid gap-1.5 text-sm font-medium">
            {t("areas.detail.fields.area")}
            <select name="area" defaultValue={shelf.area} className="h-10 rounded-lg border bg-background px-3 font-normal">
              {areas.map((area) => <option key={area.uuid} value={area.uuid}>{area.name}</option>)}
            </select>
          </label>
        </InventoryModal>
      </>}
    </section>
  )
}
