import { useState, type MouseEvent } from "react"
import { Archive, Box, DoorOpen, type LucideIcon } from "lucide-react"
import { EntityContextMenu } from "./entity-context-menu"
import { EntryPhotoViewer } from "./entry-photo-viewer"
import { getArticleIcon } from "@/utils/article-icons"
import CardPhoto from "@/components/card-photo"
import { getSmallPhotoUrl } from "@/utils/api/base"
import type { InventoryViewMode } from "@/hooks/use-inventory-view-mode"
import type { Tag } from "@/utils/api/inventory"

type CardProps = { name: string; subtitle?: string | null; icon: LucideIcon; onOpen?: () => void; onRename?: () => void; onDelete?: () => void; badge?: string; viewMode?: InventoryViewMode; tags?: Tag[]; showTags?: boolean }

type EntityCardProps = CardProps & { image?: string | null; uuid?: string }

function EntityCard(props: EntityCardProps) {
  return props.viewMode === "gallery" ? <GalleryCard {...props} /> : <PlainCard {...props} />
}

/** Mostly photo. A click opens the entry, one with the shift key or the menu shows its photos. */
function GalleryCard({ uuid, name, subtitle, icon: Icon, onOpen, onRename, onDelete, badge, image, tags = [], showTags = false }: EntityCardProps) {
  const [photosOpen, setPhotosOpen] = useState(false)
  const imageUrl = getSmallPhotoUrl(image)
  const showPhotos = uuid && image ? () => setPhotosOpen(true) : undefined

  function click(event: MouseEvent) {
    if (event.shiftKey && showPhotos) showPhotos()
    else onOpen?.()
  }

  return (
    <>
      <EntityContextMenu label={name} onPhotos={showPhotos} onRename={onRename} onDelete={onDelete}>
        {/* With the shift key, the browser would select the text up to here. */}
        <article onClick={click} onMouseDown={(event) => { if (event.shiftKey) event.preventDefault() }} className="group relative cursor-pointer overflow-hidden rounded-2xl border bg-card transition hover:border-foreground/20">
          <div className="grid aspect-square place-items-center bg-primary/10 text-primary">
            {imageUrl ? <CardPhoto src={imageUrl} className="size-full min-h-0 min-w-0 object-cover" /> : <Icon className="size-10" />}
          </div>
          <div className="grid gap-1 p-3">
            <h3 className="truncate font-medium" title={name}>{name}</h3>
            {subtitle && <p className="line-clamp-2 text-sm wrap-anywhere text-muted-foreground">{subtitle}</p>}
            {badge && <span className="justify-self-start rounded-full bg-muted px-2 py-0.5 text-xs font-medium">{badge}</span>}
            {showTags && tags.length > 0 && <div className="flex flex-wrap gap-1">{tags.map((tag) => <span key={tag.uuid} className="rounded-full border px-1.5 py-0.5 text-[10px] leading-3" style={{ borderColor: tag.color, backgroundColor: `${tag.color}18` }}>{tag.name}</span>)}</div>}
          </div>
        </article>
      </EntityContextMenu>
      {photosOpen && uuid && image && <EntryPhotoViewer entry={uuid} name={name} image={image} onClose={() => setPhotosOpen(false)} />}
    </>
  )
}

function PlainCard({ name, subtitle = null, icon: Icon, onOpen, onRename, onDelete, badge, image, viewMode = "grid", tags = [], showTags = false }: EntityCardProps) {
  const imageUrl = getSmallPhotoUrl(image)
  const compact = viewMode === "compact"
  const list = viewMode !== "grid"
  
  return (
    <EntityContextMenu label={name} onRename={onRename} onDelete={onDelete}>
      <article onClick={onOpen} className={`group relative cursor-pointer transition ${compact ? "flex min-h-12 items-center gap-3 border-b px-2 py-2 last:border-b-0 hover:bg-muted/50" : list ? "flex min-h-16 items-center gap-3 rounded-2xl border bg-card p-3 hover:border-foreground/20" : "min-h-32 rounded-2xl border bg-card p-4 hover:border-foreground/20"}`}>
        <div className={list ? "flex shrink-0 items-center" : "mb-5 flex items-start justify-between"}>
          <span className={`grid place-items-center overflow-hidden bg-primary/10 text-primary ${compact ? "size-8 rounded-lg" : "size-10 rounded-xl"}`}>
            {imageUrl ? <CardPhoto src={imageUrl} className="size-full object-cover" /> : <Icon className={compact ? "size-4" : "size-5"} />}
          </span>
          {badge && !list && <span className="rounded-full bg-muted px-2 py-0.5 text-xs font-medium">{badge}</span>}
        </div>
        <div className={list ? "min-w-0 flex-1 sm:flex sm:items-center sm:justify-between sm:gap-4" : ""}>
          <div className="min-w-0">
            <h3 className="truncate font-medium">{name}</h3>
            {subtitle && !compact && <p className={`${viewMode === "list" ? "" : "mt-1"} text-sm wrap-anywhere text-muted-foreground`}>{subtitle}</p>}
            {compact && <div className="flex flex-wrap items-center gap-x-3 gap-y-1">{subtitle && <span className="text-sm text-muted-foreground">{subtitle}</span>}{showTags && tags.map((tag) => <span key={tag.uuid} className="rounded-full border px-1.5 py-0.5 text-xs leading-4" style={{ borderColor: tag.color, backgroundColor: `${tag.color}18` }}>{tag.name}</span>)}</div>}
            {!compact && showTags && (tags.length > 0 || viewMode === "grid") && <div className={`flex flex-wrap gap-1 ${viewMode === "grid" ? "mt-1 min-h-3" : "mt-1"}`}>{tags.map((tag) => <span key={tag.uuid} className="rounded-full border px-1.5 py-0.5 text-[10px] leading-3" style={{ borderColor: tag.color, backgroundColor: `${tag.color}18` }}>{tag.name}</span>)}</div>}
          </div>
        </div>
        {badge && list && !compact && <span className="shrink-0 rounded-full bg-muted px-2 py-0.5 text-xs font-medium">{badge}</span>}
      </article>
    </EntityContextMenu>
  )
}
export const AreaCard = (props: Omit<CardProps, "icon">) => <EntityCard {...props} icon={DoorOpen} />
export const ArticleCard = ({ articleIcon, articleImage, ...props }: Omit<CardProps, "icon"> & { uuid?: string; articleIcon?: string | null; articleImage?: string | null }) => <EntityCard {...props} image={articleImage} icon={getArticleIcon(articleIcon)} />
export const BoxCard = (props: Omit<CardProps, "icon">) => <EntityCard {...props} icon={Box} />
export const ShelfCard = (props: Omit<CardProps, "icon">) => <EntityCard {...props} icon={Archive} />
