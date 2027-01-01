import { useCallback, useEffect, useState, type FormEvent } from "react"
import { ArrowLeft, Plus } from "lucide-react"
import { useTranslation } from "react-i18next"
import { Link, useNavigate, useParams } from "react-router"
import { AreaCard, ArticleCard, BoxCard } from "@/components/inventory/shared/entity-cards"
import { EntryListFilter } from "@/components/inventory/shared/EntryListFilter"
import { EntrySelection } from "@/components/inventory/shared/EntrySelection"
import { ShelfSection } from "@/components/inventory/locations/ShelfSection"
import { EntryActionBar, EntryListHeader } from "@/components/inventory/shared/entry-action-bar"
import { InventoryModal } from "@/components/inventory/shared/inventory-modal"
import { NewContainerFields } from "@/components/inventory/locations/new-container-fields"
import { SaveAsTemplateDialog } from "@/components/inventory/shared/save-as-template-dialog"
import { BoxLocationFields, type BoxLocation } from "@/components/inventory/locations/box-location-fields"
import { CopyNotice } from "@/components/inventory/shared/copy-notice"
import { DuplicateDialog } from "@/components/inventory/shared/duplicate-dialog"
import { DeleteBoxDialog } from "@/components/inventory/locations/delete-box-dialog"
import { PrintContentsDialog } from "@/components/inventory/codes/PrintContentsDialog"
import { AreaDialog } from "@/components/inventory/locations/area-dialog"
import { DeleteAreaDialog } from "@/components/inventory/locations/delete-area-dialog"
import { Button } from "@/components/ui/button"
import { InventoryViewToggle } from "@/components/inventory/shared/view-mode"
import { InventoryDisplayOptions } from "@/components/inventory/shared/InventoryDisplayOptions"
import { useEntryListFilter, withAncestors } from "@/hooks/use-entry-list-filter"
import { entryListClass, useInventoryViewMode } from "@/hooks/use-inventory-view-mode"
import { InventoryDraggable, InventoryDropTarget } from "@/components/inventory/shared"
import { FloatingCreateButton } from "@/components/inventory/shared"
import {
  inventoryApi,
  type Area,
  type Article,
  type Box,
  type Shelf,
} from "@/utils/api/inventory"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import { getBoxSummary } from "@/utils/boxes"
import { EntryHistoryCard } from "@/components/inventory/shared/entry-history"
import { EntryAttachments } from "@/components/inventory/shared/entry-attachments"
import { EntryFields } from "@/components/inventory/shared/entry-fields"
import { EntryPhotos } from "@/components/inventory/shared/entry-photos"
import { LabelFromBatch } from "@/components/inventory/codes/label-from-batch"
import { getAreaContents, getAreaOptions } from "@/utils/areas"
import { removeFavorite } from "@/utils/favorites"
import Slot from "@/slots/Slot"
import { useCan } from "@/hooks/use-can"
import { deleteOrConfirm } from "@/utils/delete-in-use"
import { changedLocation, changedOnly } from "@/utils/form-changes"

type CreateKind = "box" | "shelf"

// The server decides whether the stock is low (field low_stock), the same rule as for the notifications.
function getLowStockBadge(article: Article, label: string) {
  return article.low_stock ? label : undefined
}

// The key gives every area a page of its own, so nothing of one stays when another one is opened.
export default function AreaDetailPage() {
  const { areaId } = useParams()
  return <AreaContents key={areaId} areaId={areaId} />
}

function AreaContents({ areaId }: { areaId: string | undefined }) {
  const navigate = useNavigate()
  const { t } = useTranslation()
  const { selectedInventory: inventory } = useSelectedInventory()
  const canEdit = useCan("edit")
  const { viewMode, setViewMode } = useInventoryViewMode()
  const [duplicateOpen, setDuplicateOpen] = useState(false)
  const [templateOpen, setTemplateOpen] = useState(false)
  const [printContainer, setPrintContainer] = useState<Area | Shelf | null>(null)
  const [showTags, setShowTags] = useState(() => window.localStorage.getItem("openinvento:inventory-show-tags") === "true")
  const [showStockCount, setShowStockCount] = useState(() => window.localStorage.getItem("openinvento:inventory-show-stock-count") !== "false")
  function changeShowTags(show: boolean) {
    window.localStorage.setItem("openinvento:inventory-show-tags", String(show))
    setShowTags(show)
  }
  function changeShowStockCount(show: boolean) {
    window.localStorage.setItem("openinvento:inventory-show-stock-count", String(show))
    setShowStockCount(show)
  }

  const [area, setArea] = useState<Area | null>(null)
  const [allAreas, setAllAreas] = useState<Area[]>([])
  const [editAreaId, setEditAreaId] = useState("")
  const [boxLocation, setBoxLocation] = useState<BoxLocation | null>(null)
  // The area and everything in it, also what is in the areas inside it.
  const [entries, setEntries] = useState<Awaited<ReturnType<typeof inventoryApi.listEntries>>>([])
  const [areaDialog, setAreaDialog] = useState<{ area?: Area; parent?: string } | null>(null)
  const [areaPendingDeletion, setAreaPendingDeletion] = useState<Area | null>(null)
  const [modal, setModal] = useState<{ kind: CreateKind; item?: Shelf | Box } | null>(null)
  const [boxPendingDeletion, setBoxPendingDeletion] = useState<Box | null>(null)
  const [identifierOpen, setIdentifierOpen] = useState(false)
  const [error, setError] = useState("")
  const [saving, setSaving] = useState(false)
  const [openShelves, setOpenShelves] = useState<Record<string, boolean>>({})
  // What is in an area inside this one is on that area's page. The areas themselves are listed here.
  const subAreas = getAreaOptions(allAreas).map((option) => option.area).filter((item) => item.parent === areaId)
  const shelves = entries.filter((item) => item.type === "shelf" && item.area === areaId) as Shelf[]
  const boxes = entries.filter((item) => item.type === "box" && item.area === areaId) as Box[]
  const articles = entries.filter((item) => item.type === "article" && item.area === areaId) as Article[]
  // While the list is filtered, the shelves and boxes of what was found stay, to show where it is.
  const contents = [...subAreas, ...shelves, ...boxes, ...articles]
  const listFilter = useEntryListFilter(contents)
  const shown = withAncestors(contents, listFilter.found)
  const shownSubAreas = subAreas.filter(({ uuid }) => shown.has(uuid))
  const shownShelves = shelves.filter(({ uuid }) => shown.has(uuid))
  const shownBoxes = boxes.filter(({ uuid }) => shown.has(uuid))
  const shownArticles = articles.filter(({ uuid }) => shown.has(uuid))

  // State is set only when the requests settle, never synchronously in the effect. The error is cleared
  // when a load succeeds instead of before it starts.
  const load = useCallback(() => {
    if (!areaId) return Promise.resolve()
    return Promise.all([
      inventoryApi.listAreas(),
      inventoryApi.listEntries({ within: areaId }),
    ]).then(([allAreas, scopedEntries]) => {
      setError("")
      setArea(allAreas.find((item) => item.uuid === areaId) ?? null)
      setAllAreas(allAreas)
      setEntries(scopedEntries)
    }, (reason: unknown) => {
      setError(reason instanceof Error ? reason.message : t("areas.detail.errors.load"))
    })
  }, [areaId, t])
  useEffect(() => {
    void load()
    window.addEventListener("openinvento:inventory-moved", load)
    return () => window.removeEventListener("openinvento:inventory-moved", load)
  }, [load])

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!modal || !inventory || !areaId) return
    const form = new FormData(event.currentTarget)
    const name = form.get("name")?.toString().trim()
    if (!name) return
    const optional = (key: string) => form.get(key)?.toString() || null
    const selectedArea = modal.item ? editAreaId : areaId
    if (!selectedArea) return
    const basePayload = {
      name,
      inventory: inventory.uuid,
      area: selectedArea,
    }

    let payload: Record<string, unknown> = basePayload

    if (modal.item) {
      payload = {
        ...changedOnly({ name }, modal.item),
        ...changedLocation(modal.kind === "box" && boxLocation ? boxLocation : { area: selectedArea }, modal.item),
      }
    } else if (modal.kind === "box") {
      payload = { ...basePayload, shelf: optional("shelf") }
    }

    setSaving(true)
    try {
      if (modal.item) {
        await inventoryApi.update(
          modal.kind === "shelf" ? "shelves" : "boxes",
          modal.item.uuid,
          payload,
        )
      } else {
        await inventoryApi.create(
          modal.kind === "shelf"
            ? "shelves"
            : modal.kind === "box"
              ? "boxes"
              : "articles",
          { ...payload, template: form.get("template") ?? undefined },
        )
      }
      setModal(null)
      await load()
      window.dispatchEvent(new Event("openinvento:inventory-moved"))
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : t("areas.detail.errors.save"),
      )
    } finally {
      setSaving(false)
    }
  }
  function openBoxEditor(box: Box) {
    setEditAreaId(box.area)
    setBoxLocation({ area: box.area, shelf: box.shelf, parent_box: box.parent_box })
    setModal({ kind: "box", item: box })
  }

  async function remove(kind: "articles" | "boxes" | "shelves", uuid: string, name: string) {
    if (!window.confirm(t("areas.detail.confirmDelete", { name }))) return
    try {
      if (!await deleteOrConfirm((confirmed) => inventoryApi.remove(kind, uuid, confirmed))) return
      await load()
      window.dispatchEvent(new Event("openinvento:inventory-moved"))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("areas.detail.errors.delete"))
    }
  }

  // The entries with a card of their own: not what is inside a box or a closed shelf.
  const listedEntries = [...shownArticles.filter(({ box }) => box === null), ...shownBoxes.filter(({ parent_box }) => parent_box === null)]
    .filter(({ shelf }) => shelf === null || listFilter.active || openShelves[shelf] !== false)
  const selectableEntries = [...shownSubAreas, ...shownShelves, ...listedEntries]
  const counts = getAreaContents(areaId ?? "", entries)
  const parentArea = allAreas.find((item) => item.uuid === area?.parent)

  async function updateIdentifier(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!area) return
    const identifier = new FormData(event.currentTarget).get("identifier")?.toString().trim()
    if (!identifier) return
    setSaving(true)
    setError("")
    try {
      await inventoryApi.update<Area>("areas", area.uuid, { identifier })
      setIdentifierOpen(false)
      // Loads this page again.
      window.dispatchEvent(new Event("openinvento:inventory-moved"))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("navActions.errors.identifier"))
    } finally {
      setSaving(false)
    }
  }

  if (!area && !error) {
    return <p className="text-muted-foreground">{t("areas.detail.loading")}</p>
  }
  return (
  <section className="w-full">
    {/* Area navigation */}
    <Link to={parentArea ? `/app/areas/${parentArea.uuid}` : "/app/areas"} className="mb-5 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
      <ArrowLeft className="size-4" />
      {parentArea ? t("areas.detail.backTo", { name: parentArea.name }) : t("areas.detail.allAreas")}
    </Link>
    {error && <p className="mb-4 rounded-lg bg-destructive/10 p-3 text-sm text-destructive">{error}</p>}
    {area && 
    
    <><EntryListHeader
      actions={
        <EntryActionBar
          entry={area}
          edit={{ label: t("navActions.rename"), onSelect: () => setAreaDialog({ area }) }}
          onPrintContents={() => setPrintContainer(area)}
          onDuplicate={() => setDuplicateOpen(true)}
          onSaveAsTemplate={() => setTemplateOpen(true)}
          onEditIdentifier={() => { setError(""); setIdentifierOpen(true) }}
          onDelete={() => setAreaPendingDeletion(area)}
        />
      }
      view={<>
        <InventoryViewToggle viewMode={viewMode} setViewMode={setViewMode} />
        <InventoryDisplayOptions viewMode={viewMode} setViewMode={setViewMode} showTags={showTags} setShowTags={changeShowTags} showStockCount={showStockCount} setShowStockCount={changeShowStockCount} />
      </>}
      create={canEdit && <>
        <Button variant="outline" onClick={() => setAreaDialog({ parent: areaId })}><Plus /> {t("areas.detail.actions.area")}</Button>
        <Button variant="outline" onClick={() => setModal({ kind: "shelf" })}><Plus /> {t("areas.detail.actions.shelf")}</Button>
        <Button variant="outline" onClick={() => setModal({ kind: "box" })}><Plus /> {t("areas.detail.actions.box")}</Button>
      </>}
    >
      <h1 className="text-3xl font-semibold tracking-tight">{area.name}</h1>
      <p className="mt-2 text-muted-foreground">{[
        t("areas.detail.summaryArticles", { count: counts.articles }),
        t("areas.detail.summaryBoxes", { count: counts.boxes }),
        t("areas.detail.summaryShelves", { count: counts.shelves }),
        ...(counts.areas > 0 ? [t("areas.detail.summarySubAreas", { count: counts.areas })] : []),
      ].join(" · ")}</p>
    </EntryListHeader>

    <CopyNotice entry={area} />
    <EntryListFilter state={listFilter} />
    {listFilter.active && listFilter.found.size === 0 && (
      <p className="rounded-2xl border border-dashed bg-muted/20 p-8 text-center text-sm text-muted-foreground">{t("search.empty")}</p>
    )}
    <EntrySelection key={areaId} entries={selectableEntries} matching={listFilter.found}>
    {shownSubAreas.length > 0 && (
      <div className="mb-6">
        <h2 className="mb-3 text-lg font-semibold">{t("areas.detail.subAreas")}</h2>
        <div className={entryListClass(viewMode)}>
          {shownSubAreas.map((subArea) => (
            <AreaCard
              key={subArea.uuid}
              uuid={subArea.uuid}
              viewMode={viewMode}
              name={subArea.name}
              image={subArea.image}
              onOpen={() => navigate(`/app/areas/${subArea.uuid}`)}
              onRename={() => setAreaDialog({ area: subArea })}
              onDelete={() => setAreaPendingDeletion(subArea)}
            />
          ))}
        </div>
      </div>
    )}
    <InventoryDropTarget target={{ kind: "area", id: areaId ?? "" }}>

    <div className="space-y-6">
      {/* Articles can live directly in an area without a shelf. */}
      {shownArticles.filter((article) => article.shelf === null && article.box === null).length > 0 && (
        <div>
          <h2 className="mb-3 text-lg font-semibold">{t("areas.detail.articles")}</h2>
          <div className={entryListClass(viewMode)}>
            {shownArticles.filter((article) => article.shelf === null && article.box === null).map((article) => (
              <InventoryDraggable key={article.uuid} item={{ kind: "article", id: article.uuid }}>
                <ArticleCard
                  uuid={article.uuid}
                  viewMode={viewMode}
                  tags={article.tags ?? article.tag_details}
                  showTags={showTags}
                  name={article.name}
                  articleIcon={article.icon}
                  articleImage={article.image}
                  subtitle={showStockCount ? t("areas.detail.inStock", { count: article.quantity }) : undefined}
                  badge={getLowStockBadge(article, t("areas.detail.lowStock"))}
                  onOpen={() => navigate(`/app/articles/${article.uuid}`)}
                  onRename={() => navigate(`/app/articles/${article.uuid}`)}
                  onDelete={() => void remove("articles", article.uuid, article.name)}
                />
              </InventoryDraggable>
            ))}
          </div>
        </div>
      )}

      {/* Shelves are optional containers for grouped inventory. */}
      {shownShelves.map((shelf) => (
        <ShelfSection
          key={shelf.uuid}
          shelf={shelf}
          viewMode={viewMode}
          showTags={showTags}
          showStockCount={showStockCount}
          boxes={shownBoxes}
          articles={shownArticles}
          isOpen={listFilter.active || openShelves[shelf.uuid] !== false}
          onToggle={() =>
            setOpenShelves((state) => ({
              ...state,
              [shelf.uuid]: openShelves[shelf.uuid] === false,
            }))
          }
          onOpenShelf={() => navigate(`/app/shelves/${shelf.uuid}`)}
          onCreateArticle={() =>
            navigate(`/app/areas/${shelf.area}/articles/new?shelf=${shelf.uuid}`)
          }
          onEditShelf={() => {
            setEditAreaId(shelf.area)
            setModal({ kind: "shelf", item: shelf })
          }}
          onPrintShelf={() => setPrintContainer(shelf)}
          onDeleteShelf={() =>
            void remove("shelves", shelf.uuid, shelf.name)
          }
          onOpenBox={(box) => navigate(`/app/boxes/${box.uuid}`)}
          onEditBox={openBoxEditor}
          onDeleteBox={(box) =>
            setBoxPendingDeletion(box)
          }
          onOpenArticle={(article) =>
            navigate(`/app/articles/${article.uuid}`)
          }
          onDeleteArticle={(article) =>
            void remove("articles", article.uuid, article.name)
          }
        />
      ))}

      {/* Only the outer boxes: an inner box is on the page of the box it is in. */}
      {shownBoxes.filter((box) => box.shelf === null && box.parent_box === null).length > 0 && (
        <div>
          <h2 className="mb-3 text-lg font-semibold">{t("areas.detail.otherItems")}</h2>
          <div className={entryListClass(viewMode)}>
            {shownBoxes
              .filter((box) => box.shelf === null && box.parent_box === null)
              .map((box) => (
                <InventoryDraggable
                  key={box.uuid}
                  item={{ kind: "box", id: box.uuid }}
                >
                  <InventoryDropTarget
                    target={{ kind: "box", id: box.uuid }}
                  >
                    <BoxCard
                      uuid={box.uuid}
                      viewMode={viewMode}
                      name={box.name}
                      image={box.image}
                      subtitle={getBoxSummary(t, box.uuid, shownBoxes, shownArticles)}
                      onOpen={() => navigate(`/app/boxes/${box.uuid}`)}
                      onRename={() => openBoxEditor(box)}
                      onDelete={() =>
                        setBoxPendingDeletion(box)
                      }
                    />
                  </InventoryDropTarget>
                </InventoryDraggable>
              ))}
          </div>
        </div>
      )}
    </div></InventoryDropTarget></EntrySelection></>}

    {/* Create and edit inventory modal */}
    <InventoryModal
      title={modal ? t(`areas.detail.modal.${modal.item ? "edit" : "new"}`, { kind: t(`areas.detail.actions.${modal.kind}`) }) : ""}
      open={modal !== null}
      submitting={saving}
      onClose={() => setModal(null)}
      onSubmit={save}
    >
      {modal && !modal.item ? <NewContainerFields key={modal.kind} type={modal.kind} label={t("areas.detail.fields.name")} /> : <label className="grid gap-1.5 text-sm font-medium">
        {t("areas.detail.fields.name")}
        <input
          autoFocus
          name="name"
          defaultValue={modal?.item?.name}
          required
          className="h-10 rounded-lg border bg-background px-3 font-normal"
        />
      </label>}

      {modal?.item?.type === "box" && boxLocation && (
        <BoxLocationFields box={modal.item} areas={allAreas} value={boxLocation} onChange={setBoxLocation} />
      )}

      {modal?.item?.type === "shelf" && <label className="grid gap-1.5 text-sm font-medium">
        {t("areas.detail.fields.area")}
        <select name="area" value={editAreaId} 
          onChange={(event) => {
            setEditAreaId(event.target.value)
          }} 
          className="h-10 min-w-0 rounded-lg border bg-background px-3 font-normal">
          
          {getAreaOptions(allAreas).map((option) => <option key={option.area.uuid} value={option.area.uuid}>{option.label}</option>)}
        </select>
      </label>}

      {modal?.kind === "box" && !modal.item && (
        <label className="grid gap-1.5 text-sm font-medium">
          {t("areas.detail.fields.shelf")}
          <select
            name="shelf"
            className="h-10 rounded-lg border bg-background px-3 font-normal"
          >
            <option value="">{t("areas.detail.notOnShelf")}</option>
            {shelves.map((shelf) => (
              <option key={shelf.uuid} value={shelf.uuid}>
                {shelf.name}
              </option>
            ))}
          </select>
        </label>
      )}

    </InventoryModal>

    <InventoryModal
      title={t("navActions.identifierTitle", { kind: t("navActions.area") })}
      open={identifierOpen}
      submitting={saving}
      onClose={() => setIdentifierOpen(false)}
      onSubmit={updateIdentifier}
    >
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <label className="grid gap-1.5 text-sm font-medium">
        {t("navActions.identifier")}
        <input autoFocus name="identifier" maxLength={30} defaultValue={area?.identifier} required className="h-10 rounded-lg border bg-background px-3 font-normal" />
      </label>
      <p className="text-xs text-muted-foreground">{t("manageCodes.identifierPrintedHint")}</p>
    </InventoryModal>

    <DeleteBoxDialog box={boxPendingDeletion} onClose={() => setBoxPendingDeletion(null)} onDeleted={load} />
    <AreaDialog target={areaDialog} areas={allAreas} onClose={() => setAreaDialog(null)} onSaved={load} />
    <DeleteAreaDialog
      area={areaPendingDeletion}
      onClose={() => setAreaPendingDeletion(null)}
      onDeleted={async (parent) => {
        if (areaPendingDeletion) removeFavorite(`area:${areaPendingDeletion.uuid}`)
        // Without the area itself there is no page to show.
        if (areaPendingDeletion?.uuid === areaId) await navigate(parent ? `/app/areas/${parent}` : "/app/areas", { replace: true })
        else await load()
      }}
    />

    {area && <div className="mt-8 grid gap-4">
      <EntryFields key={`fields-${area.uuid}`} entry={area.uuid} />
      <EntryPhotos key={`photos-${area.uuid}`} entry={area.uuid} name={area.name} main={area.image} onMainChange={(image) => setArea((current) => current && { ...current, image })} />
      <EntryAttachments key={`attachments-${area.uuid}`} entry={area.uuid} />
      <LabelFromBatch key={`label-${area.uuid}`} entry={area} onDetached={(change) => setArea((current) => current && { ...current, ...change })} />
    </div>}
    {area && <Slot name="entry-details" entryUuid={area.uuid} entryType="area" className="mt-8" />}
    {area && <EntryHistoryCard entryUuid={area.uuid} createdAt={area.created_at} updatedAt={area.updated_at} className="mt-4" />}
    {area && !modal && !areaDialog && !identifierOpen && !printContainer && !duplicateOpen && !templateOpen && <FloatingCreateButton areaId={areaId} articleTo={`/app/areas/${areaId}/articles/new`} desktopOnly />}

    <DuplicateDialog entry={duplicateOpen ? area : null} onClose={() => setDuplicateOpen(false)} />
    <SaveAsTemplateDialog entry={templateOpen ? area : null} onClose={() => setTemplateOpen(false)} />
    <PrintContentsDialog container={printContainer} onClose={() => setPrintContainer(null)} />
  </section>)
}
