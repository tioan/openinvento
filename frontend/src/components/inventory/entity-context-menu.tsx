import { useEffect, useRef, useState, type ReactNode, type TouchEvent } from "react"
import { Archive, Images, MoreHorizontal, Pencil, Trash2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { useTranslation } from "react-i18next"

type Props = {
  children: ReactNode
  label: string
  /** What a touch hold does instead of opening the menu, which then only the button opens. */
  onHold?: () => void
  onPhotos?: () => void
  onRename?: () => void
  onStatus?: () => void
  onDelete?: () => void
}

// A finger is never quite still. Further than this it scrolls or drags.
const HOLD_TOLERANCE = 10

/** Context actions work with a right click, the button, or a 550 ms touch hold. */
export function EntityContextMenu({ children, label, onHold, onPhotos, onRename, onStatus, onDelete }: Props) {
  const [open, setOpen] = useState(false)
  const hold = useRef<number | undefined>(undefined)
  const touch = useRef<{ x: number; y: number } | null>(null)
  const held = useRef(false)
  const hasActions = onPhotos || onRename || onStatus || onDelete
  const { t } = useTranslation()

  useEffect(() => () => window.clearTimeout(hold.current), [])

  function startHold(event: TouchEvent) {
    clearHold()
    held.current = false
    if (!onHold && !hasActions) return
    touch.current = { x: event.touches[0].clientX, y: event.touches[0].clientY }
    hold.current = window.setTimeout(() => {
      held.current = true
      if (onHold) onHold()
      else setOpen(true)
    }, 550)
  }

  function clearHold() {
    window.clearTimeout(hold.current)
    touch.current = null
  }

  return (
    <div
      className="relative"
      onContextMenu={(event) => {
        if (event.target instanceof Element && event.target.closest("[data-floating-create-button]")) return
        // Android sends this during a touch hold, which has its own action.
        if (onHold && (touch.current || held.current)) event.preventDefault()
        else if (hasActions) { event.preventDefault(); setOpen(true) }
      }}
      // The click at the end of a hold would open the entry or undo what the hold did.
      onClickCapture={(event) => {
        if (held.current) { event.preventDefault(); event.stopPropagation() }
        held.current = false
      }}
      onTouchStart={startHold}
      onTouchMove={(event) => {
        const { clientX, clientY } = event.touches[0]
        if (touch.current && Math.hypot(clientX - touch.current.x, clientY - touch.current.y) > HOLD_TOLERANCE) clearHold()
      }}
      onTouchEnd={clearHold}
      onTouchCancel={clearHold}
    >
      {children}
      {hasActions && <Button
          aria-label={t("actions.actionsFor", { label })}
          // On a photo, the button needs a background to be seen.
          className={`absolute top-2 right-2 opacity-100 sm:opacity-0 sm:group-hover:opacity-100 ${onPhotos ? "bg-background/80" : ""}`}
          variant="ghost"
          size="icon-sm"
          onClick={(event) => { event.stopPropagation(); setOpen((value) => !value) }}
        >
          <MoreHorizontal />
        </Button>}
      {hasActions && open && (
        <>
          <button className="fixed inset-0 z-20 cursor-default" aria-label={t("actions.closeActions")} onClick={() => setOpen(false)} />
          <div className="absolute top-10 right-2 z-30 w-40 rounded-lg border bg-popover p-1 shadow-lg">
            {onPhotos &&
            <button className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-muted" onClick={() => { setOpen(false); onPhotos() }}>
              <Images className="size-3.5" />
              {t("actions.showPhotos")}
            </button>}
            {onRename && 
            <button className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-muted" onClick={() => { setOpen(false); onRename() }}>
              <Pencil className="size-3.5" /> 
              {t("actions.rename")}
            </button>}
            {onStatus &&
            <button className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-muted" onClick={() => { setOpen(false); onStatus() }}>
              <Archive className="size-3.5 shrink-0" />
              {t("entryStatus.change")}
            </button>}
            {onDelete && 
            <button className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-sm text-destructive hover:bg-destructive/10" onClick={() => { setOpen(false); onDelete() }}>
              <Trash2 className="size-3.5" />
              {t("actions.delete")}
            </button>}
          </div>
        </>
      )}
    </div>
  )
}
