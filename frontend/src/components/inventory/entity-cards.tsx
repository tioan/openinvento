import { useState, type MouseEvent } from "react"
import { Archive, Box, DoorOpen, type LucideIcon } from "lucide-react"
import { useTranslation } from "react-i18next"
import { EntityContextMenu } from "./entity-context-menu"
import { EntryPhotoViewer } from "./entry-photo-viewer"
import { EntryStatusDialog } from "./entry-status"
import { getArticleIcon } from "@/utils/article-icons"
import CardPhoto from "@/components/card-photo"
import { getSmallPhotoUrl } from "@/utils/api/base"
import type { InventoryViewMode } from "@/hooks/use-inventory-view-mode"
import type { Tag } from "@/utils/api/inventory"
import { SelectionCheckbox } from "@/components/bulk/SelectionCheckbox"
import { useCardSelection, useSelectionStart } from "@/hooks/use-entry-selection"
import { useAccess } from "@/hooks/use-can"
import type { EntryType } from "@/slots/slot-manager"
import type { EntryStatus } from "@/utils/entry-status"

type PlaceCardProps = Omit<CardProps, "icon"> & { image?: string | null }
type CardProps = { uuid?: string; name: string; subtitle?: string | null; icon: LucideIcon; onOpen?: () => void; onRename?: () => void; onDelete?: () => void; badge?: string; status?: EntryStatus; viewMode?: InventoryViewMode; tags?: Tag[]; showTags?: boolean }

type EntityCardProps = CardProps & { type: EntryType; image?: string | null }
type ShownCardProps = Omit<EntityCardProps, "status"> & { onStatus?: () => void }

/** The menu has only what the role allows. Lists with such a menu show entries of the selected inventory. */
function EntityCard({ onRename, onDelete, status = "active", badge, subtitle, ...props }: EntityCardProps) {
  const { t } = useTranslation()
  const can = useAccess()
  const [statusOpen, setStatusOpen] = useState(false)
  const statusName = status !== "active" && t(`entryStatus.names.${status}`)
  // The compact list has no room for a badge.
  const isCompact = props.viewMode === "compact"
  const join = (...texts: (string | false | null | undefined)[]) => texts.filter(Boolean).join(" · ") || undefined
  const Card = props.viewMode === "gallery" ? GalleryCard : PlainCard
  return <>
    <Card
      {...props} subtitle={join(subtitle, isCompact && statusName)} badge={join(!isCompact && statusName, badge)}
      onRename={can("edit") ? onRename : undefined} onDelete={can("delete") ? onDelete : undefined}
      onStatus={onRename && props.uuid && can("edit") ? () => setStatusOpen(true) : undefined}
    />
    {/* A card can be dragged, and React passes the events of the dialog on to it. */}
    {statusOpen && props.uuid && <div className="contents" onPointerDown={(event) => event.stopPropagation()} onKeyDown={(event) => event.stopPropagation()}>
      <EntryStatusDialog entry={props.uuid} onClose={() => setStatusOpen(false)} />
    </div>}
  </>
}

/** With the shift key, the browser would select the text up to here. */
function keepText(event: MouseEvent) {
  if (event.shiftKey) event.preventDefault()
}

/** Mostly photo. A click opens the entry, one with the shift key or the menu shows its photos. */
function GalleryCard({ uuid, type, name, subtitle, icon: Icon, onOpen, onRename, onStatus, onDelete, badge, image, tags = [], showTags = false }: ShownCardProps) {
  const [photosOpen, setPhotosOpen] = useState(false)
  const imageUrl = getSmallPhotoUrl(image)
  // While entries are being selected, a click selects the entry instead of opening it.
  const selection = useCardSelection(uuid, type)
  const startSelection = useSelectionStart(uuid, type)
  const showPhotos = uuid && image && !selection ? () => setPhotosOpen(true) : undefined

  function click(event: MouseEvent) {
    if (selection) selection.toggle(event.shiftKey)
    else if (event.shiftKey && showPhotos) showPhotos()
    else onOpen?.()
  }

  return (
    <>
      <EntityContextMenu label={name} onHold={startSelection} onPhotos={showPhotos} onRename={selection ? undefined : onRename} onStatus={selection ? undefined : onStatus} onDelete={selection ? undefined : onDelete}>
        <article onClick={click} onMouseDown={keepText} className={`${selection?.selected ? "ring-2 ring-primary " : ""}group relative cursor-pointer overflow-hidden rounded-2xl border bg-card transition hover:border-foreground/20`}>
          {selection && <SelectionCheckbox selection={selection} name={name} className="absolute top-3 right-3 z-10" />}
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

function PlainCard({ uuid, type, name, subtitle = null, icon: Icon, onOpen, onRename, onStatus, onDelete, badge, image, viewMode = "grid", tags = [], showTags = false }: ShownCardProps) {
  const imageUrl = getSmallPhotoUrl(image)
  const compact = viewMode === "compact"
  const list = viewMode !== "grid"
  // While entries are being selected, a click selects the entry instead of opening it.
  const selection = useCardSelection(uuid, type)
  const startSelection = useSelectionStart(uuid, type)

  return (
    <EntityContextMenu label={name} onHold={startSelection} onRename={selection ? undefined : onRename} onStatus={selection ? undefined : onStatus} onDelete={selection ? undefined : onDelete}>
      <article onClick={selection ? (event) => selection.toggle(event.shiftKey) : onOpen} onMouseDown={selection ? keepText : undefined} className={`${selection?.selected ? "ring-2 ring-primary " : ""}group relative cursor-pointer transition ${compact ? "flex min-h-12 items-center gap-3 border-b px-2 py-2 last:border-b-0 hover:bg-muted/50" : list ? "flex min-h-16 items-center gap-3 rounded-2xl border bg-card p-3 hover:border-foreground/20" : "min-h-32 rounded-2xl border bg-card p-4 hover:border-foreground/20"}`}>
        <div className={list ? "flex shrink-0 items-center" : "mb-5 flex items-start justify-between"}>
          <span className={`grid place-items-center overflow-hidden bg-primary/10 text-primary ${compact ? "size-8 rounded-lg" : "size-10 rounded-xl"}`}>
            {imageUrl ? <CardPhoto src={imageUrl} className="size-full object-cover" /> : <Icon className={compact ? "size-4" : "size-5"} />}
          </span>
          {badge && !list && !selection && <span className="rounded-full bg-muted px-2 py-0.5 text-xs font-medium">{badge}</span>}
        </div>
        {selection && <SelectionCheckbox selection={selection} name={name} className={list ? "order-first" : "absolute top-4 right-4"} />}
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
export const AreaCard = (props: PlaceCardProps) => <EntityCard {...props} icon={DoorOpen} type="area" />
export const ArticleCard = ({ articleIcon, articleImage, ...props }: Omit<CardProps, "icon"> & { articleIcon?: string | null; articleImage?: string | null }) => <EntityCard {...props} image={articleImage} icon={getArticleIcon(articleIcon)} type="article" />
export const BoxCard = (props: PlaceCardProps) => <EntityCard {...props} icon={Box} type="box" />
export const ShelfCard = (props: PlaceCardProps) => <EntityCard {...props} icon={Archive} type="shelf" />
