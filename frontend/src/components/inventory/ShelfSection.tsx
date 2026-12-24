import { ArrowRight, ChevronDown, Pencil, Trash2 } from "lucide-react"
import { useTranslation } from "react-i18next"
import { ArticleCard, BoxCard } from "@/components/inventory/entity-cards"
import { Button } from "@/components/ui/button"
import {
  InventoryDraggable,
  InventoryDropTarget,
} from "@/components/inventory/inventory-dnd"
import type { Article, Box, Shelf } from "@/utils/api/inventory"
import { getBoxSummary } from "@/utils/boxes"
import { entryListClass, type InventoryViewMode } from "@/hooks/use-inventory-view-mode"

type ShelfSectionProps = {
  shelf: Shelf
  viewMode: InventoryViewMode
  showTags?: boolean
  showStockCount?: boolean
  boxes: Box[]
  articles: Article[]
  isOpen: boolean
  onToggle: () => void
  onOpenShelf: () => void
  onEditShelf: () => void
  onDeleteShelf: () => void
  onOpenBox: (box: Box) => void
  onEditBox: (box: Box) => void
  onDeleteBox: (box: Box) => void
  onOpenArticle: (article: Article) => void
  onDeleteArticle: (article: Article) => void
}

// The server decides whether the stock is low (field low_stock), the same rule as for the notifications.
function getLowStockBadge(article: Article, label: string) {
  return article.low_stock ? label : undefined
}

export function ShelfSection({
  shelf,
  viewMode,
  showTags = false,
  showStockCount = true,
  boxes,
  articles,
  isOpen,
  onToggle,
  onOpenShelf,
  onEditShelf,
  onDeleteShelf,
  onOpenBox,
  onEditBox,
  onDeleteBox,
  onOpenArticle,
  onDeleteArticle,
}: ShelfSectionProps) {
  const { t } = useTranslation()
  const sectionBoxes = boxes.filter((box) => box.shelf === shelf.uuid && box.parent_box === null)
  const sectionArticles = articles.filter(
    (article) => article.shelf === shelf.uuid && article.box === null,
  )

  return (
    <InventoryDraggable
      item={{ kind: "shelf", id: shelf.uuid }}
    >
      <InventoryDropTarget target={{ kind: "shelf", id: shelf.uuid }}>
        <div className="rounded-2xl border bg-muted/15">
          {/* The actions sit next to the toggle, not inside it: a button can't contain other buttons. */}
          <div className="flex items-center gap-1 pr-4">
            <button
              type="button"
              className="flex min-w-0 flex-1 items-center gap-3 p-4 text-left"
              aria-expanded={isOpen}
              onClick={onToggle}
            >
              <ChevronDown
                className={`size-4 shrink-0 transition ${isOpen ? "" : "-rotate-90"}`}
              />
              <span className="font-semibold">{shelf.name}</span>
              <span className="text-sm text-muted-foreground">
                {t("areas.detail.itemCount", {
                  count: sectionBoxes.length + sectionArticles.length,
                })}
              </span>
            </button>
            <Button
              title={t("shelves.open", { name: shelf.name })}
              aria-label={t("shelves.open", { name: shelf.name })}
              variant="ghost"
              size="icon-xs"
              onClick={onOpenShelf}
            >
              <ArrowRight />
            </Button>
            <Button
              title={t("areas.detail.renameShelf")}
              aria-label={t("areas.detail.renameShelf")}
              variant="ghost"
              size="icon-xs"
              onClick={onEditShelf}
            >
              <Pencil />
            </Button>
            <Button
              title={t("areas.detail.deleteShelf")}
              aria-label={t("areas.detail.deleteShelf")}
              variant="ghost"
              size="icon-xs"
              onClick={onDeleteShelf}
            >
              <Trash2 />
            </Button>
          </div>

          {isOpen && (
            <div className="border-t p-4">
              <div className={entryListClass(viewMode)}>
                {sectionBoxes.map((box) => (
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
                        subtitle={getBoxSummary(t, box.uuid, boxes, articles)}
                        onOpen={() => onOpenBox(box)}
                        onRename={() => onEditBox(box)}
                        onDelete={() => onDeleteBox(box)}
                      />
                    </InventoryDropTarget>
                  </InventoryDraggable>
                ))}
                {sectionArticles.map((article) => (
                  <InventoryDraggable
                    key={article.uuid}
                    item={{ kind: "article", id: article.uuid }}
                  >
                    <ArticleCard
                      uuid={article.uuid}
                      viewMode={viewMode}
                        tags={article.tags ?? article.tag_details}
                        showTags={showTags}
                      name={article.name}
                      articleIcon={article.icon}
                      articleImage={article.image}
                      subtitle={showStockCount ? t("areas.detail.inStock", {
                        count: article.quantity,
                      }) : undefined}
                      badge={getLowStockBadge(
                        article,
                        t("areas.detail.lowStock"),
                      )}
                      onOpen={() => onOpenArticle(article)}
                      onRename={() => onOpenArticle(article)}
                      onDelete={() => onDeleteArticle(article)}
                    />
                  </InventoryDraggable>
                ))}
              </div>

              {sectionBoxes.length + sectionArticles.length === 0 && (
                <p className="py-3 text-sm text-muted-foreground">
                  {t("areas.detail.nothingStored")}
                </p>
              )}
            </div>
          )}
        </div>
      </InventoryDropTarget>
    </InventoryDraggable>
  )
}
