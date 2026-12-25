import { useRef, type KeyboardEvent, type TouchEvent } from "react"
import { ChevronLeft, ChevronRight, LayoutGrid, X } from "lucide-react"
import { flushSync } from "react-dom"
import { useTranslation } from "react-i18next"

import CardPhoto from "@/components/card-photo"
import { Button } from "@/components/ui/button"
import { Dialog, DialogClose, DialogContent, DialogTitle } from "@/components/ui/dialog"

// How far a finger has to move sideways, in pixels.
const SWIPE_DISTANCE = 50

type PhotoViewerProps = {
  /** small: the version for the overview. */
  photos: { src: string; alt: string; small?: string }[]
  /** The photo to show, or null while the viewer is closed. */
  index: number | null
  onIndexChange: (index: number | null) => void
  /** Shows all photos as tiles while index is null, and a way back there from each photo. */
  overview?: { title: string; onClose: () => void }
}

const buttonClass = "absolute z-10 rounded-full bg-black/60 text-white hover:bg-black/80 hover:text-white focus-visible:ring-3 focus-visible:ring-white/70"

/** Photos one at a time over the whole window, with buttons, the arrow keys or by swiping. Can also show all of them as tiles. */
export function PhotoViewer({ photos, index, onIndexChange, overview }: PhotoViewerProps) {
  const { t } = useTranslation()
  const touchStart = useRef<{ x: number; y: number } | null>(null)
  const tiles = useRef<HTMLUListElement>(null)
  const overviewButton = useRef<HTMLButtonElement>(null)
  const photo = index === null ? undefined : photos[index]
  const several = photos.length > 1

  function move(step: number) {
    if (index !== null && several) onIndexChange((index + step + photos.length) % photos.length)
  }

  // What had the focus disappears in both directions, and the keys need it to stay inside the viewer.
  function openFromOverview(next: number) {
    flushSync(() => onIndexChange(next))
    overviewButton.current?.focus()
  }

  function backToOverview() {
    flushSync(() => onIndexChange(null))
    if (index !== null) tiles.current?.querySelectorAll("button")[index]?.focus()
  }

  function close() {
    onIndexChange(null)
    overview?.onClose()
  }

  function moveWithKey(event: KeyboardEvent) {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return
    event.preventDefault()
    move(event.key === "ArrowLeft" ? -1 : 1)
  }

  function startSwipe(event: TouchEvent) {
    // Two fingers zoom.
    touchStart.current = event.touches.length === 1 ? { x: event.touches[0].clientX, y: event.touches[0].clientY } : null
  }

  function endSwipe(event: TouchEvent) {
    const start = touchStart.current
    touchStart.current = null
    // Inside a zoomed page, a finger moves the picture around.
    if (!start || (window.visualViewport?.scale ?? 1) > 1.01) return
    const { clientX, clientY } = event.changedTouches[0]
    const sideways = clientX - start.x
    if (Math.abs(sideways) >= SWIPE_DISTANCE && Math.abs(sideways) > Math.abs(clientY - start.y)) move(sideways > 0 ? -1 : 1)
  }

  return (
    <Dialog
      open={photo !== undefined || overview !== undefined}
      onOpenChange={(open, { reason }) => {
        if (open) return
        if (reason === "escape-key" && photo && overview) backToOverview()
        else close()
      }}
    >
      <DialogContent
        showCloseButton={false}
        className="inset-0 top-0 left-0 flex h-dvh max-w-none translate-x-0 translate-y-0 items-center justify-center rounded-none bg-black/90 p-0 ring-0 sm:max-w-none"
        onKeyDown={moveWithKey}
        onTouchStart={startSwipe}
        onTouchEnd={endSwipe}
        onClick={(event) => { if (event.target === event.currentTarget) close() }}
      >
        <DialogTitle className={photo || !overview ? "sr-only" : "absolute top-0 left-0 w-full truncate py-5 pr-16 pl-4 text-white"}>{photo?.alt ?? overview?.title}</DialogTitle>
        {photo && <img key={photo.src} src={photo.src} alt={photo.alt} className="max-h-full max-w-full object-contain" />}
        {overview && (
          // Stays while a photo is open, so that the tiles aren't loaded again on the way back.
          <ul ref={tiles} className={`absolute inset-x-0 top-14 bottom-0 auto-rows-max grid-cols-2 gap-2 overflow-y-auto overscroll-contain p-4 pt-1 sm:grid-cols-3 lg:grid-cols-5 ${photo ? "hidden" : "grid"}`}>
            {photos.map(({ src, small, alt }, number) => (
              <li key={src}>
                <button
                  type="button" aria-label={t("photoViewer.openNumber", { name: alt, number: number + 1, count: photos.length })}
                  className="block aspect-square w-full cursor-zoom-in overflow-hidden rounded-lg bg-white/10 outline-none focus-visible:ring-3 focus-visible:ring-white"
                  onClick={() => openFromOverview(number)}
                >
                  <CardPhoto src={small ?? src} className="size-full object-cover" />
                </button>
                {/* A photo can belong to something else than the title, such as an article in a kit. The button names it too. */}
                {alt !== overview.title && <p aria-hidden="true" className="truncate pt-1 text-xs text-white/80">{alt}</p>}
              </li>
            ))}
          </ul>
        )}
        <DialogClose render={<Button type="button" variant="ghost" size="icon-lg" className={`${buttonClass} top-3 right-3`} aria-label={t("photoViewer.close")} />}>
          <X className="size-5" />
        </DialogClose>
        {photo && overview && (
          <Button ref={overviewButton} type="button" variant="ghost" size="lg" className={`${buttonClass} top-3 left-3`} onClick={backToOverview}><LayoutGrid />{t("photoViewer.overview")}</Button>
        )}
        {several && index !== null && (
          <>
            <Button type="button" variant="ghost" size="icon-lg" className={`${buttonClass} top-1/2 left-3 -translate-y-1/2`} onClick={() => move(-1)} aria-label={t("photoViewer.previous")}><ChevronLeft className="size-6" /></Button>
            <Button type="button" variant="ghost" size="icon-lg" className={`${buttonClass} top-1/2 right-3 -translate-y-1/2`} onClick={() => move(1)} aria-label={t("photoViewer.next")}><ChevronRight className="size-6" /></Button>
            <p aria-live="polite" className="absolute bottom-3 left-1/2 -translate-x-1/2 rounded-full bg-black/60 px-3 py-1 text-sm text-white">
              {t("photoViewer.position", { number: index + 1, count: photos.length })}
            </p>
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}
