import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { expect, type Locator, type Page } from '@playwright/test'
import { prepareZXingModule, readBarcodes } from 'zxing-wasm/reader'
import { python, t } from '../support.ts'
import { call } from './api.ts'

prepareZXingModule({
  overrides: { wasmBinary: readFileSync(createRequire(import.meta.url).resolve('zxing-wasm/reader/zxing_reader.wasm')) },
})

/** Every test of labels in advance runs at both widths. */
export const screens = [
  { name: 'desktop', viewport: { width: 1280, height: 900 } },
  { name: 'phone', viewport: { width: 390, height: 844 } },
]

export type Batch = { uuid: string; count: number; assigned: number; unassigned: number; note: string }

/** The text for a number of things. */
export const counted = (key: string, count: number, values: Record<string, string | number> = {}) =>
  t(`${key}_${count === 1 ? 'one' : 'other'}`, { count, ...values })

/** A code as it is printed for people. */
export const shown = (code: string) => `${code.slice(0, 4)}-${code.slice(4)}`

/** The request with this method to an address that ends like this, once its answer is there. */
export const answerOf = (page: Page, method: string, end: string | RegExp) => page.waitForResponse((response) => {
  const { pathname } = new URL(response.url())
  return response.request().method() === method && (typeof end === 'string' ? pathname.endsWith(end) : end.test(pathname))
})

/**
 * An inventory of its own for a test, which is selected then. Its name comes last in the list, because other tests take
 * the first one.
 */
export async function newInventory(page: Page, name: string): Promise<string> {
  const { uuid } = await call(page, 'POST', '/api/inventories/', { name: `ZZ ${name}` })
  return uuid
}

export const selectInventory = (page: Page, uuid: string) =>
  page.evaluate((selected) => localStorage.setItem('selectedInventoryUuid', selected), uuid)

export const deleteInventory = (page: Page, uuid: string) => call(page, 'DELETE', `/api/inventories/${uuid}/?include_busy=true`)

export const newBatch = (page: Page, inventory: string, count: number, note = ''): Promise<Batch> =>
  call(page, 'POST', '/api/codes/batches/', { inventory, count, note })

export const batchesOf = (page: Page, inventory: string): Promise<Batch[]> => call(page, 'GET', `/api/codes/batches/?inventory=${inventory}`)

/** What is in the QR codes of a downloaded label or of a ZIP with several: the codes, without the address around them. */
export async function readCodes(file: Buffer): Promise<string[]> {
  const isZip = file.subarray(0, 2).toString() === 'PK'
  const pictures = isZip ? (JSON.parse(execFileSync(python, ['-c', [
    'import base64, io, json, sys, zipfile',
    'files = zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read()))',
    'print(json.dumps([base64.b64encode(files.read(name)).decode() for name in sorted(files.namelist())]))',
  ].join('\n')], { input: file, maxBuffer: 1e8 }).toString()) as string[]).map((picture) => Buffer.from(picture, 'base64')) : [file]
  const codes = []
  for (const picture of pictures) {
    const [found] = await readBarcodes(new Uint8Array(picture), { formats: ['QRCode'], tryHarder: true })
    expect(found?.text, 'the label has a code that can be read').toBeTruthy()
    codes.push(found.text.split('/').at(-1) ?? '')
  }
  return codes
}

/** The free codes of a batch, read from its labels like a person would, because the server never lists them. */
export async function freeCodes(page: Page, batch: Batch): Promise<string[]> {
  const token = (await page.context().cookies()).find((cookie) => cookie.name === 'csrftoken')?.value ?? ''
  const response = await page.request.post(`/api/codes/batches/${batch.uuid}/sheet/`, {
    data: { paper: 'tape', media: 'tze-24-360', layout: 'large' }, headers: { 'X-CSRFToken': token, Referer: page.url() },
  })
  expect(response.ok(), await response.text().catch(() => '')).toBe(true)
  return readCodes(await response.body())
}

export const assign = (page: Page, code: string, entry: string) => call(page, 'POST', `/api/codes/labels/${code}/assign/`, { entry })

/** Like look(), for something further down on a long page: each width scrolls to it. */
export async function lookAt(page: Page, target: Locator, name: string) {
  const folder = process.env.E2E_SHOTS
  if (!folder) return
  const size = page.viewportSize()
  for (const { name: screen, viewport } of screens) {
    await page.setViewportSize(viewport)
    await target.evaluate((element) => element.scrollIntoView({ block: 'center' }))
    await page.waitForTimeout(250)
    await page.screenshot({ path: `${folder}/${name}-${screen}.png` })
  }
  if (size) await page.setViewportSize(size)
}
