import { useCallback, useEffect, useState } from "react"
import { Plus, Warehouse } from "lucide-react"
import { useTranslation } from "react-i18next"
import { useNavigate } from "react-router"
import { AreaCard, ArticleCard } from "@/components/inventory/entity-cards"
import { AreaDialog } from "@/components/inventory/area-dialog"
import { DeleteAreaDialog } from "@/components/inventory/delete-area-dialog"
import { Button } from "@/components/ui/button"
import BaseScreen from "@/layouts/BaseScreen"
import { inventoryApi, type Area, type Article } from "@/utils/api/inventory"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import { getAreaOptions } from "@/utils/areas"

export default function AreasPage() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { selectedInventory: inventory } = useSelectedInventory()
  const [areas, setAreas] = useState<Area[]>([])
  const [articlesWithoutArea, setArticlesWithoutArea] = useState<Article[]>([])
  const [modal, setModal] = useState<{ area?: Area } | null>(null)
  const [areaPendingDeletion, setAreaPendingDeletion] = useState<Area | null>(null)
  const [error, setError] = useState("")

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
  useEffect(() => { void load() }, [load])
  // Areas inside another area are on its page.
  const topAreas = getAreaOptions(areas).filter((option) => option.depth === 0).map((option) => option.area)

  async function removeArticle(article: Article) {
    if (!window.confirm(t("areas.detail.confirmDelete", { name: article.name }))) return
    try {
      await inventoryApi.remove("articles", article.uuid)
      await load()
    }
    catch (reason) { setError(reason instanceof Error ? reason.message : t("areas.errors.delete")) }
  }

  return (
    <BaseScreen
      fullWidth
      title={t("areas.title")}
      description={t("areas.description")}
      actions={
        <Button onClick={() => setModal({})} disabled={!inventory}>
          <Plus /> {t("areas.newArea")}
        </Button>
      }
    >
      {error && (
        <p className="mb-4 rounded-lg bg-destructive/10 p-3 text-sm text-destructive">
          {error}
        </p>
      )}

      {!inventory && !error ? (
        <Empty
          title={t("areas.empty.noInventory.title")}
          text={t("areas.empty.noInventory.text")}
        />
      ) : topAreas.length === 0 ? (
        <Empty
          title={t("areas.empty.noAreas.title")}
          text={t("areas.empty.noAreas.text")}
          action={() => setModal({})}
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {topAreas.map((area) => (
            <AreaCard 
              key={area.uuid} 
              name={area.name} 
              onOpen={() => navigate(`/app/areas/${area.uuid}`)} 
              onRename={() => setModal({ area })} 
              onDelete={() => setAreaPendingDeletion(area)} 
            />
          ))}
        </div>
      )}

      {articlesWithoutArea.length > 0 && (
        <section className="mt-8">
          <h2 className="mb-3 text-lg font-semibold">{t("articles.page.noArea")}</h2>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4 2xl:grid-cols-6">
            {articlesWithoutArea.map((article) => (
              <ArticleCard
                key={article.uuid}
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

      <AreaDialog target={modal} areas={areas} onClose={() => setModal(null)} onSaved={load} />
      <DeleteAreaDialog area={areaPendingDeletion} onClose={() => setAreaPendingDeletion(null)} onDeleted={load} />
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
