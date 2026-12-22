import { useRef, type KeyboardEvent, type TouchEvent } from "react"
import { ChevronLeft, ChevronRight, X } from "lucide-react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Dialog, DialogClose, DialogContent, DialogTitle } from "@/components/ui/dialog"

// How far a finger has to move sideways, in pixels.
const SWIPE_DISTANCE = 50

type PhotoViewerProps = {
  photos: { src: string; alt: string }[]
  /** The photo to show, or null while the viewer is closed. */
  index: number | null
  onIndexChange: (index: number | null) => void
}

const buttonClass = "absolute z-10 rounded-full bg-black/60 text-white hover:bg-black/80 hover:text-white focus-visible:ring-3 focus-visible:ring-white/70"

/** Photos one at a time over the whole window, with buttons, the arrow keys or by swiping. */
export function PhotoViewer({ photos, index, onIndexChange }: PhotoViewerProps) {
  const { t } = useTranslation()
  const touchStart = useRef<{ x: number; y: number } | null>(null)
  const photo = index === null ? undefined : photos[index]
  const several = photos.length > 1

  function move(step: number) {
    if (index !== null && several) onIndexChange((index + step + photos.length) % photos.length)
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
    <Dialog open={photo !== undefined} onOpenChange={(open) => { if (!open) onIndexChange(null) }}>
      <DialogContent
        showCloseButton={false}
        className="inset-0 top-0 left-0 flex h-dvh max-w-none translate-x-0 translate-y-0 items-center justify-center rounded-none bg-black/90 p-0 ring-0 sm:max-w-none"
        onKeyDown={moveWithKey}
        onTouchStart={startSwipe}
        onTouchEnd={endSwipe}
        onClick={(event) => { if (event.target === event.currentTarget) onIndexChange(null) }}
      >
        <DialogTitle className="sr-only">{photo?.alt}</DialogTitle>
        {photo && <img key={photo.src} src={photo.src} alt={photo.alt} className="max-h-full max-w-full object-contain" />}
        <DialogClose render={<Button type="button" variant="ghost" size="icon-lg" className={`${buttonClass} top-3 right-3`} aria-label={t("photoViewer.close")} />}>
          <X className="size-5" />
        </DialogClose>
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
