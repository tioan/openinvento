import { ArrowRight, ChevronDown, Pencil, Plus, Printer, Trash2 } from "lucide-react"
import { useTranslation } from "react-i18next"
import { ArticleCard, BoxCard } from "@/components/inventory/entity-cards"
import { Button } from "@/components/ui/button"
import {
  InventoryDraggable,
  InventoryDropTarget,
} from "@/components/inventory/inventory-dnd"
import type { Article, Box, Shelf } from "@/utils/api/inventory"
import { getBoxSummary } from "@/utils/boxes"
import { SelectionCheckbox } from "@/components/bulk/SelectionCheckbox"
import { useCan } from "@/hooks/use-can"
import { useCardSelection } from "@/hooks/use-entry-selection"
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
  onCreateArticle: () => void
  onEditShelf: () => void
  onPrintShelf: () => void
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
  onCreateArticle,
  onEditShelf,
  onPrintShelf,
  onDeleteShelf,
  onOpenBox,
  onEditBox,
  onDeleteBox,
  onOpenArticle,
  onDeleteArticle,
}: ShelfSectionProps) {
  const { t } = useTranslation()
  const canEdit = useCan("edit")
  const canDelete = useCan("delete")
  const selection = useCardSelection(shelf.uuid, "shelf")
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
          <div className={`flex items-center gap-1 pr-4 ${selection ? "pl-4" : ""}`}>
            {selection && <SelectionCheckbox selection={selection} name={shelf.name} />}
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
            {/* No room for it on a phone, the page of the shelf has the button too. */}
            {canEdit && <Button
              title={t("printContents.shelf", { name: shelf.name })}
              aria-label={t("printContents.shelf", { name: shelf.name })}
              variant="ghost"
              size="icon-xs"
              className="max-sm:hidden"
              onClick={onPrintShelf}
            >
              <Printer />
            </Button>}
            {canEdit && <Button
              title={t("areas.detail.renameShelf")}
              aria-label={t("areas.detail.renameShelf")}
              variant="ghost"
              size="icon-xs"
              onClick={onEditShelf}
            >
              <Pencil />
            </Button>}
            {canDelete && <Button
              title={t("areas.detail.deleteShelf")}
              aria-label={t("areas.detail.deleteShelf")}
              variant="ghost"
              size="icon-xs"
              onClick={onDeleteShelf}
            >
              <Trash2 />
            </Button>}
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
                        status={box.status}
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
                      status={article.status}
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
                {canEdit && <Button
                  type="button"
                  variant="outline"
                  className={`w-full text-muted-foreground ${
                    viewMode === "grid" || viewMode === "gallery"
                      ? "h-auto min-h-32 flex-col gap-3 rounded-2xl border-dashed bg-card p-4 hover:border-primary/40 hover:bg-primary/5 hover:text-primary"
                      : viewMode === "compact"
                        ? "h-12 justify-start gap-3 rounded-none border-0 bg-transparent px-2 hover:bg-muted/50 hover:text-foreground"
                        : "h-auto min-h-16 justify-start gap-3 rounded-2xl border-dashed bg-card p-3 hover:border-primary/40 hover:bg-primary/5 hover:text-primary"
                  }`}
                  onClick={onCreateArticle}
                >
                  <span className={`grid shrink-0 place-items-center rounded-xl bg-primary/10 text-primary ${
                    viewMode === "compact" ? "size-8" : "size-10"
                  }`}>
                    <Plus className={viewMode === "compact" ? "size-4" : "size-5"} />
                  </span>
                  <span>{t("areas.detail.addArticleToShelf")}</span>
                </Button>}
              </div>
            </div>
          )}
        </div>
      </InventoryDropTarget>
    </InventoryDraggable>
  )
}
