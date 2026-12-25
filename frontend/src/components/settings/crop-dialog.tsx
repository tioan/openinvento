import { useEffect, useId, useRef, useState, type ComponentProps, type KeyboardEvent, type PointerEvent, type RefObject } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { FieldError } from "@/components/ui/field"
import { centered, drawCrop, insidePicture, MAX_ZOOM, moved, type Crop } from "@/utils/picture-crop"
import { PROFILE_IMAGE_SIZE } from "@/utils/profile-image"

const KEYS: Record<string, [number, number]> = { ArrowLeft: [-0.05, 0], ArrowRight: [0.05, 0], ArrowUp: [0, -0.05], ArrowDown: [0, 0.05] }
const ZOOM_STEP = 0.1

type CropCanvasProps = Omit<ComponentProps<"canvas">, "ref"> & { canvas: RefObject<HTMLCanvasElement | null>; picture: ImageBitmap; crop: Crop }

/** A component of its own, because the dialog adds its content to the page later than its parent runs effects. */
function CropCanvas({ canvas, picture, crop, ...props }: CropCanvasProps) {
  useEffect(() => {
    if (canvas.current) drawCrop(canvas.current, picture, crop)
  }, [canvas, picture, crop])
  return <canvas ref={canvas} width={PROFILE_IMAGE_SIZE} height={PROFILE_IMAGE_SIZE} {...props} />
}

type CropDialogProps = {
  picture: ImageBitmap
  /** Gets the square part as a JPEG. An error it throws is shown. */
  onUse: (picture: Blob) => Promise<void>
  onClose: () => void
}

/** Choose the square part of a picture: move it with the mouse, a finger or the arrow keys, zoom with the slider or two fingers. */
export function CropDialog({ picture, onUse, onClose }: CropDialogProps) {
  const { t } = useTranslation()
  const zoomId = useId()
  const canvas = useRef<HTMLCanvasElement>(null)
  const pointers = useRef(new Map<number, { x: number; y: number }>())
  const [crop, setCrop] = useState(() => centered(picture))
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const move = (right: number, down: number) => setCrop((current) => moved(picture, current, right, down))
  const zoomTo = (change: (zoom: number) => number) => setCrop((current) => insidePicture(picture, { ...current, zoom: change(current.zoom) }))

  function movePointer(event: PointerEvent<HTMLCanvasElement>) {
    const before = pointers.current.get(event.pointerId)
    if (!before) return
    const now = { x: event.clientX, y: event.clientY }
    const other = [...pointers.current].find(([id]) => id !== event.pointerId)?.[1]
    const width = event.currentTarget.getBoundingClientRect().width
    pointers.current.set(event.pointerId, now)
    // With two fingers each one moves the picture by half, so that it follows the middle between them.
    const share = other ? 2 : 1
    move((now.x - before.x) / width / share, (now.y - before.y) / width / share)
    if (!other) return
    const distance = (point: { x: number; y: number }) => Math.max(Math.hypot(point.x - other.x, point.y - other.y), 1)
    const factor = distance(now) / distance(before)
    zoomTo((zoom) => zoom * factor)
  }

  const releasePointer = (event: PointerEvent) => pointers.current.delete(event.pointerId)

  function handleKey(event: KeyboardEvent) {
    const step = KEYS[event.key]
    if (step) move(...step)
    else if (event.key === "+") zoomTo((zoom) => zoom + ZOOM_STEP)
    else if (event.key === "-") zoomTo((zoom) => zoom - ZOOM_STEP)
    else return
    event.preventDefault()
  }

  async function save() {
    setSaving(true)
    setError(null)
    try {
      const blob = await new Promise<Blob | null>((resolve) => canvas.current?.toBlob(resolve, "image/jpeg", 0.92))
      if (!blob) throw new Error(t("imageUpload.processError"))
      await onUse(blob)
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : t("imageUpload.processError"))
      setSaving(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !saving) onClose() }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("settings.picture.cropTitle")}</DialogTitle>
          <DialogDescription>{t("settings.picture.cropDescription")}</DialogDescription>
        </DialogHeader>
        <div className="relative mx-auto w-full max-w-72 overflow-hidden rounded-lg">
          <CropCanvas
            canvas={canvas}
            picture={picture}
            crop={crop}
            tabIndex={0}
            role="img"
            aria-label={t("settings.picture.cropArea")}
            className="peer block aspect-square w-full cursor-move touch-none"
            onPointerDown={(event) => {
              event.currentTarget.setPointerCapture(event.pointerId)
              pointers.current.set(event.pointerId, { x: event.clientX, y: event.clientY })
            }}
            onPointerMove={movePointer}
            onPointerUp={releasePointer}
            onPointerCancel={releasePointer}
            onKeyDown={handleKey}
          />
          {/* What lies outside of the circle is darker, because the picture is shown round. */}
          <div className="pointer-events-none absolute inset-0 rounded-full shadow-[0_0_0_100vmax_rgb(0_0_0/0.5)] ring-2 ring-white peer-focus-visible:ring-4 peer-focus-visible:ring-ring" />
        </div>
        <div className="grid gap-1.5">
          <label htmlFor={zoomId} className="text-sm font-medium">{t("settings.picture.zoom")}</label>
          <input
            id={zoomId}
            type="range"
            min={1}
            max={MAX_ZOOM}
            step="any"
            value={crop.zoom}
            onChange={(event) => { const zoom = Number(event.target.value); zoomTo(() => zoom) }}
            className="w-full accent-primary"
          />
        </div>
        <FieldError>{error}</FieldError>
        <DialogFooter>
          <Button type="button" variant="outline" disabled={saving} onClick={onClose}>{t("actions.cancel")}</Button>
          <Button type="button" disabled={saving} onClick={() => void save()}>{t(saving ? "settings.accountSaving" : "settings.picture.use")}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
