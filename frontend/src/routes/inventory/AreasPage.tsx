import { useCallback, useEffect, useState, type FormEvent } from "react"
import { Plus, Warehouse } from "lucide-react"
import { useTranslation } from "react-i18next"
import { useNavigate } from "react-router"
import { AreaCard, ArticleCard } from "@/components/inventory/entity-cards"
import { EntryListFilter } from "@/components/inventory/EntryListFilter"
import { EntrySelection } from "@/components/inventory/EntrySelection"
import { InventoryViewToggle } from "@/components/inventory/view-mode"
import { InventoryModal } from "@/components/inventory/inventory-modal"
import { NewContainerFields } from "@/components/inventory/new-container-fields"
import { Button } from "@/components/ui/button"
import BaseScreen from "@/layouts/BaseScreen"
import { inventoryApi, type Area, type Article } from "@/utils/api/inventory"
import { useEntryListFilter } from "@/hooks/use-entry-list-filter"
import { useCan } from "@/hooks/use-can"
import { entryListClass, useInventoryViewMode } from "@/hooks/use-inventory-view-mode"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import { deleteOrConfirm } from "@/utils/delete-in-use"

export default function AreasPage() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { selectedInventory: inventory } = useSelectedInventory()
  const canEdit = useCan("edit")
  const { viewMode, setViewMode } = useInventoryViewMode()
  const [areas, setAreas] = useState<Area[]>([])
  const [articlesWithoutArea, setArticlesWithoutArea] = useState<Article[]>([])
  const [modal, setModal] = useState<{ area?: Area } | null>(null)
  const [error, setError] = useState("")
  const [saving, setSaving] = useState(false)
  const listFilter = useEntryListFilter([...areas, ...articlesWithoutArea])
  const shownAreas = areas.filter(({ uuid }) => listFilter.found.has(uuid))
  const shownArticles = articlesWithoutArea.filter(({ uuid }) => listFilter.found.has(uuid))

  // State is set only when the requests settle, never synchronously in the effect. The error is cleared
  // when a load succeeds instead of before it starts.
  const load = useCallback(() => Promise.all([
    inventoryApi.listAreas(),
    inventoryApi.listArticles({ root: true }),
  ]).then(([nextAreas, nextArticles]) => {
    setError("")
    setAreas(nextAreas)
    setArticlesWithoutArea(nextArticles)
  }, (reason: unknown) => {
    setError(reason instanceof Error ? reason.message : t("areas.errors.load"))
  }), [t])
  useEffect(() => {
    void load()
    window.addEventListener("openinvento:inventory-moved", load)
    return () => window.removeEventListener("openinvento:inventory-moved", load)
  }, [load])

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const name = form.get("name")?.toString().trim()
    if (!name || !inventory) return
    setSaving(true)
    try {
      if (modal?.area) await inventoryApi.update("areas", modal.area.uuid, { name })
      else await inventoryApi.create("areas", { name, inventory: inventory.uuid, template: form.get("template") ?? undefined })
      setModal(null); 
      window.dispatchEvent(new Event("openinvento:inventory-moved"))
    } catch (reason) { setError(reason instanceof Error ? reason.message : t("areas.errors.save")) }
    finally { setSaving(false) }
  }
  async function remove(area: Area) {
    if (!window.confirm(t("areas.confirmDelete", { name: area.name }))) return
    try {
      if (!await deleteOrConfirm((confirmed) => inventoryApi.remove("areas", area.uuid, confirmed))) return
      window.dispatchEvent(new Event("openinvento:inventory-moved"))
    }
    catch (reason) { setError(reason instanceof Error ? reason.message : t("areas.errors.delete")) }
  }
  async function removeArticle(article: Article) {
    if (!window.confirm(t("areas.detail.confirmDelete", { name: article.name }))) return
    try {
      if (!await deleteOrConfirm((confirmed) => inventoryApi.remove("articles", article.uuid, confirmed))) return
      await load()
    }
    catch (reason) { setError(reason instanceof Error ? reason.message : t("areas.errors.delete")) }
  }

  return (
    <BaseScreen
      fullWidth
      title={t("areas.title")}
      description={t("areas.description")}
      actions={canEdit &&
        <Button onClick={() => setModal({})}>
          <Plus /> {t("areas.newArea")}
        </Button>
      }
    >
      {error && (
        <p className="mb-4 rounded-lg bg-destructive/10 p-3 text-sm text-destructive">
          {error}
        </p>
      )}

      <EntryListFilter state={listFilter} />
      <EntrySelection entries={[...shownAreas, ...shownArticles]}>
      {listFilter.active && listFilter.found.size === 0 ? (
        <p className="rounded-2xl border border-dashed bg-muted/20 p-8 text-center text-sm text-muted-foreground">{t("search.empty")}</p>
      ) : !inventory && !error ? (
        <Empty
          title={t("areas.empty.noInventory.title")}
          text={t("areas.empty.noInventory.text")}
        />
      ) : areas.length === 0 ? (
        <Empty
          title={t("areas.empty.noAreas.title")}
          text={canEdit ? t("areas.empty.noAreas.text") : ""}
          action={canEdit ? () => setModal({}) : undefined}
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {shownAreas.map((area) => (
            <AreaCard 
              key={area.uuid} 
              uuid={area.uuid}
              name={area.name} 
              image={area.image}
              onOpen={() => navigate(`/app/areas/${area.uuid}`)} 
              onRename={() => setModal({ area })} 
              onDelete={() => void remove(area)} 
            />
          ))}
        </div>
      )}

      {shownArticles.length > 0 && (
        <section className="mt-8">
          <div className="mb-3 flex items-center justify-between gap-2">
            <h2 className="text-lg font-semibold">{t("articles.page.noArea")}</h2>
            <InventoryViewToggle viewMode={viewMode} setViewMode={setViewMode} />
          </div>
          <div className={entryListClass(viewMode)}>
            {shownArticles.map((article) => (
              <ArticleCard
                key={article.uuid}
                uuid={article.uuid}
                viewMode={viewMode}
                name={article.name}
                articleIcon={article.icon}
                articleImage={article.image}
                subtitle={t("areas.detail.inStock", { count: article.quantity })}
                onOpen={() => navigate(`/app/articles/${article.uuid}`)}
                onRename={() => navigate(`/app/articles/${article.uuid}`)}
                onDelete={() => void removeArticle(article)}
              />
            ))}
          </div>
        </section>
      )}

      </EntrySelection>

      <InventoryModal 
        title={modal?.area ? t("areas.renameArea") : t("areas.newArea")}
        open={modal !== null} 
        submitting={saving} 
        onClose={() => setModal(null)} 
        onSubmit={save}
      >
        {modal && !modal.area ? <NewContainerFields type="area" label={t("areas.areaName")} placeholder={t("areas.namePlaceholder")} /> : <label className="grid gap-1.5 text-sm font-medium">
          {t("areas.areaName")}
          <input 
            autoFocus 
            name="name" 
            defaultValue={modal?.area?.name} 
            className="h-10 rounded-lg border bg-background px-3 font-normal outline-none focus:ring-2 focus:ring-ring" 
            placeholder={t("areas.namePlaceholder")}
            required
          />
        </label>}
      </InventoryModal>
    </BaseScreen>
  );
}

function Empty({ title, text, action }: { title: string; text: string; action?: () => void }) {
  const { t } = useTranslation()
  return (
    <div className="grid min-h-72 place-items-center rounded-2xl border border-dashed bg-muted/20 p-8 text-center">
      <div>
        <Warehouse className="mx-auto mb-3 size-8 text-muted-foreground" />
        <h2 className="font-semibold">{title}</h2>
        <p className="mt-1 max-w-sm text-sm text-muted-foreground">{text}</p>
        
        {action && (
          <Button className="mt-4" onClick={action}>
            <Plus /> {t("areas.createArea")}
          </Button>
        )}
      </div>
    </div>
  );
}
