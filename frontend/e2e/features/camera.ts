import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import type { Page } from '@playwright/test'
import { prepareZXingModule, writeBarcode } from 'zxing-wasm/writer'

prepareZXingModule({
  overrides: { wasmBinary: readFileSync(createRequire(import.meta.url).resolve('zxing-wasm/writer/zxing_writer.wasm')) },
})

type CameraWindow = Window & { showCode: (svg: string | null) => Promise<void> }

/** Replaces the camera with a drawn picture. Call it before the page is opened. */
export const useDrawnCamera = (page: Page) => page.addInitScript(() => {
  const canvas = Object.assign(document.createElement('canvas'), { width: 480, height: 480 })
  const context = canvas.getContext('2d')!
  context.imageSmoothingEnabled = false
  let code: HTMLImageElement | null = null
  let shade = 0
  setInterval(() => {
    // Something has to change, or the stream has no new pictures.
    shade = (shade + 1) % 20
    context.fillStyle = `rgb(${235 + shade}, 255, 255)`
    context.fillRect(0, 0, 480, 480)
    if (code) context.drawImage(code, 90, 90, 300, 300)
  }, 40)
  navigator.mediaDevices.getUserMedia = async () => canvas.captureStream()
  ;(window as unknown as CameraWindow).showCode = async (svg) => {
    if (!svg) { code = null; return }
    const image = new Image()
    image.src = `data:image/svg+xml,${encodeURIComponent(svg)}`
    await image.decode()
    code = image
  }
})

/** Holds the label of an entry in front of the camera, or nothing. */
export async function show(page: Page, entry: { identifier: string } | null) {
  const svg = entry && (await writeBarcode(entry.identifier, { format: 'QRCode' })).svg
  await page.evaluate((code) => (window as unknown as CameraWindow).showCode(code), svg)
}
