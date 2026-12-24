/** The square part of a picture that is used: its center in pixels of the picture, and how far it is zoomed in. */
export type Crop = { x: number; y: number; zoom: number }

type Size = { width: number; height: number }

export const MAX_ZOOM = 5

const between = (value: number, lowest: number, highest: number) => Math.min(Math.max(value, lowest), highest)

/** Length of the sides of the square, in pixels of the picture. */
export const cropSide = ({ width, height }: Size, zoom: number) => Math.min(width, height) / zoom

/** The nearest crop that lies inside the picture. */
export function insidePicture(picture: Size, crop: Crop): Crop {
  const zoom = between(crop.zoom, 1, MAX_ZOOM)
  const half = cropSide(picture, zoom) / 2
  return { zoom, x: between(crop.x, half, picture.width - half), y: between(crop.y, half, picture.height - half) }
}

export const centered = ({ width, height }: Size): Crop => ({ x: width / 2, y: height / 2, zoom: 1 })

/** Move the picture under the square, by a share of the side of the square. */
export function moved(picture: Size, crop: Crop, right: number, down: number) {
  const side = cropSide(picture, crop.zoom)
  return insidePicture(picture, { ...crop, x: crop.x - right * side, y: crop.y - down * side })
}

export function drawCrop(canvas: HTMLCanvasElement, picture: ImageBitmap, crop: Crop) {
  const context = canvas.getContext("2d")
  if (!context) return
  const side = cropSide(picture, crop.zoom)
  // Behind transparent pictures, as in the backend.
  context.fillStyle = "white"
  context.fillRect(0, 0, canvas.width, canvas.height)
  context.imageSmoothingQuality = "high"
  context.drawImage(picture, crop.x - side / 2, crop.y - side / 2, side, side, 0, 0, canvas.width, canvas.height)
}
