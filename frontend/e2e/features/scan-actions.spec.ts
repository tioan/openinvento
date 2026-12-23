import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { expect, test, type Page } from '@playwright/test'
import { prepareZXingModule, writeBarcode } from 'zxing-wasm/writer'
import { has, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { button, expectFitsOnPhone, takeScreenshot } from './helpers.ts'

test.skip(!has('src/components/scan/ScanFlow.tsx'), 'no actions after a scan')

prepareZXingModule({
  overrides: { wasmBinary: readFileSync(createRequire(import.meta.url).resolve('zxing-wasm/writer/zxing_writer.wasm')) },
})

type Entry = { uuid: string; name: string; identifier: string; parent: string | null; quantity: number }

let made: Fixtures
let area: Entry
let shelf: Entry
let box: Entry
let otherBox: Entry
let screws: Entry
let drill: Entry

const read = (page: Page, entry: Entry): Promise<Entry> => call(page, 'GET', `/api/entries/${entry.uuid}/`)
const quantityOf = async (page: Page, entry: Entry) => (await read(page, entry)).quantity
const parentOf = async (page: Page, entry: Entry) => (await read(page, entry)).parent

test.beforeEach(async ({ page }) => {
  await page.goto('/app/dashboard')
  made = new Fixtures(page, (await selectedInventory(page)).uuid)
  const create = async (name: string, data: object): Promise<Entry> =>
    call(page, 'GET', `/api/entries/${await made.entry(name, data)}/`)
  area = await create('Scan cellar', { type: 'area' })
  shelf = await create('Scan shelf', { type: 'shelf', parent: area.uuid })
  box = await create('Scan box', { type: 'box', parent: shelf.uuid })
  otherBox = await create('Other scan box', { type: 'box', parent: area.uuid })
  screws = await create('Scan screws', { parent: area.uuid, quantity: 10, stock_tracking: true })
  drill = await create('Scan drill', { parent: area.uuid, quantity: 1 })
})
test.afterEach(() => made.remove())

const sheet = (page: Page) => page.locator('[data-slot=sheet-content]')
const press = (page: Page, key: string, values?: Record<string, string | number>) =>
  sheet(page).getByRole('button', { name: t(key, values), exact: true }).click()
const results = (page: Page) => page.getByRole('list', { name: t('scanActions.results') }).getByRole('listitem')
const keepSwitch = (page: Page) => page.getByRole('switch', { name: t('scanActions.keep') })

/** The scanner that types like a keyboard. */
async function openExternal(page: Page) {
  await page.goto('/app/codemanagement')
  await button(page, 'manageCodes.useExternalBarcodeScanner').click()
}

async function type(page: Page, ...entries: Entry[]) {
  await expect(page.getByRole('textbox', { name: t('barcodeInput.label') })).toBeFocused()
  for (const entry of entries) {
    await page.keyboard.type(entry.identifier)
    await page.keyboard.press('Enter')
  }
}

test('take and add, and undo it', async ({ page }) => {
  await openExternal(page)
  await type(page, screws)
  await expect(sheet(page)).toContainText(area.name)
  await expect(sheet(page)).toContainText(t('areas.detail.inStock', { count: 10 }))
  await expectFitsOnPhone(page)
  await press(page, 'scanActions.more')
  await press(page, 'scanActions.take')
  await expect(sheet(page)).toHaveCount(0)
  await expect(results(page).first()).toContainText(t('scanActions.taken', { amount: 2, name: screws.name, quantity: 8 }))
  await expectFitsOnPhone(page)

  await type(page, screws)
  await press(page, 'scanActions.add')
  await expect(results(page).first()).toContainText(t('scanActions.added', { amount: 1, name: screws.name, quantity: 9 }))
  await results(page).nth(1).getByRole('button').click()
  await expect(results(page).nth(1)).toContainText(t('scanActions.undone'))
  expect(await quantityOf(page, screws)).toBe(11)
})

test('refuse to take more than there is', async ({ page }) => {
  await openExternal(page)
  await type(page, drill)
  await sheet(page).getByRole('textbox').fill('5')
  await press(page, 'scanActions.take')
  await expect(sheet(page).getByRole('alert')).toHaveText(t('scanActions.errors.notEnough', { quantity: 1 }))
  await expectFitsOnPhone(page)
  expect(await quantityOf(page, drill)).toBe(1)
})

test('move an entry to a scanned place, and undo it', async ({ page }) => {
  await openExternal(page)
  await type(page, drill)
  // Without stock tracking, moving comes first.
  await expect(sheet(page).getByRole('button').first()).toHaveText(t('scanActions.move'))
  await press(page, 'scanActions.move')
  await expect(page.getByRole('status')).toHaveText(t('scanActions.scanPlace', { name: drill.name }))
  await type(page, screws)
  await expect(page.getByRole('alert')).toContainText(t('scanActions.errors.noPlace', { entry: drill.name, name: screws.name }))
  await expectFitsOnPhone(page)
  await type(page, box)
  await expect(results(page).first()).toContainText(t('scanActions.moved', { name: drill.name, place: box.name }))
  expect(await parentOf(page, drill)).toBe(box.uuid)
  await results(page).first().getByRole('button').click()
  await expect(results(page).first()).toContainText(t('scanActions.undone'))
  expect(await parentOf(page, drill)).toBe(area.uuid)
})

test('undo leaves an entry that somebody moved on', async ({ page }) => {
  await openExternal(page)
  await type(page, drill)
  await press(page, 'scanActions.move')
  await type(page, box)
  await expect(results(page)).toHaveCount(1)
  await call(page, 'PATCH', `/api/entries/${drill.uuid}/`, { parent: otherBox.uuid })
  await results(page).first().getByRole('button').click()
  await expect(results(page).first()).toContainText(t('scanActions.errors.movedMeanwhile'))
  expect(await parentOf(page, drill)).toBe(otherBox.uuid)
})

test('put several things into a box, then into another one', async ({ page }) => {
  await openExternal(page)
  await type(page, box)
  await press(page, 'scanActions.putIn')
  await expect(page.getByText(t('scanActions.kept.move', { place: box.name }))).toBeVisible()
  // Faster than the server answers.
  await type(page, screws, drill)
  await expect(results(page)).toHaveCount(2)
  expect([await parentOf(page, screws), await parentOf(page, drill)]).toEqual([box.uuid, box.uuid])

  await type(page, otherBox)
  await expect(page.getByText(t('scanActions.newTarget.question'))).toBeVisible()
  await expectFitsOnPhone(page)
  await button(page, 'scanActions.newTarget.switch', { place: otherBox.name }).click()
  await type(page, drill)
  await expect(results(page)).toHaveCount(3)
  expect(await parentOf(page, drill)).toBe(otherBox.uuid)

  await type(page, box)
  await button(page, 'scanActions.newTarget.move', { name: box.name, place: otherBox.name }).click()
  await expect(results(page)).toHaveCount(4)
  expect(await parentOf(page, box)).toBe(otherBox.uuid)
})

test('keep an action for the next codes until it is switched off', async ({ page }) => {
  await openExternal(page)
  await keepSwitch(page).click()
  await type(page, screws)
  await press(page, 'scanActions.take')
  await expect(page.getByText(t('scanActions.kept.take', { amount: 1 }))).toBeVisible()
  // The trigger pulled twice takes two.
  await type(page, screws, screws)
  await expect(results(page)).toHaveCount(3)
  expect(await quantityOf(page, screws)).toBe(7)
  await type(page, drill, drill)
  await expect(results(page).first()).toHaveAttribute('data-result', 'failed')
  await expect(results(page).first()).toContainText(t('scanActions.errors.notEnough', { quantity: 0 }))
  await expectFitsOnPhone(page)
  // A place has no stock, so the sheet asks.
  await type(page, box)
  await expect(sheet(page)).toBeVisible()
  await page.keyboard.press('Escape')
  await page.getByRole('switch').click()
  await type(page, screws)
  await expect(sheet(page)).toBeVisible()
  expect(await quantityOf(page, screws)).toBe(7)
})

test('ask which recorded piece is gone, unless its number was scanned', async ({ page }) => {
  await call(page, 'POST', `/api/entries/${screws.uuid}/pieces/`, { pieces: [{ serial_number: 'SCAN-A' }, { serial_number: 'SCAN-B' }] })
  await openExternal(page)
  await type(page, screws)
  await press(page, 'scanActions.take')
  const question = page.getByRole('dialog', { name: /./ }).filter({ hasText: 'SCAN-A' })
  await question.getByText('SCAN-A').click()
  await expectFitsOnPhone(page)
  await question.getByRole('button', { name: t('articles.pieces.save'), exact: true }).click()
  await expect(results(page)).toHaveCount(1)

  await type(page, { ...screws, identifier: 'SCAN-B' })
  await press(page, 'scanActions.take')
  await expect(results(page)).toHaveCount(2)
  const gone = async () => {
    const { pieces } = await call(page, 'GET', `/api/entries/${screws.uuid}/pieces/`)
    return pieces.filter((piece: { gone_at: string | null }) => piece.gone_at).length
  }
  expect(await gone()).toBe(2)

  await type(page, { ...screws, identifier: 'SCAN-B' })
  await press(page, 'articles.pieces.back')
  await expect(results(page)).toHaveCount(3)
  expect([await gone(), await quantityOf(page, screws)]).toEqual([1, 9])
})

test('choose between several matches, and open an entry', async ({ page }) => {
  for (const entry of [screws, drill]) {
    await call(page, 'PATCH', `/api/entries/${entry.uuid}/`, { barcodes_input: [{ kind: 'other', value: 'SCAN-SAME' }] })
  }
  await openExternal(page)
  await type(page, { ...screws, identifier: 'SCAN-SAME' })
  await page.getByRole('dialog').getByRole('button', { name: drill.name }).click()
  await expect(sheet(page)).toContainText(drill.name)
  await press(page, 'scanActions.open')
  await expect(page).toHaveURL(new RegExp(`/app/articles/${drill.uuid}`))
})

test('a kept action does not run by itself in another inventory', async ({ page }) => {
  const other = await call(page, 'POST', '/api/inventories/', { name: 'Scan elsewhere' })
  try {
    const lamp: Entry = await call(page, 'POST', '/api/entries/', { inventory: other.uuid, name: 'Scan lamp', type: 'article', quantity: 3 })
    await openExternal(page)
    await type(page, lamp)
    await expect(sheet(page)).toContainText('Scan elsewhere')
    await press(page, 'scanActions.move')
    await type(page, box)
    await expect(page.getByRole('alert')).toContainText(t('scanActions.errors.otherInventory', { name: box.name, entry: lamp.name }))
    await button(page, 'scanActions.cancelMove').click()
    await keepSwitch(page).click()
    await type(page, screws)
    await press(page, 'scanActions.take')
    await type(page, lamp)
    await expect(sheet(page)).toBeVisible()
    expect(await quantityOf(page, lamp)).toBe(3)
  } finally {
    await call(page, 'DELETE', `/api/inventories/${other.uuid}/`)
  }
})

test('say what is stored when no answer arrives', async ({ page }) => {
  await openExternal(page)
  await page.route('**/stock/', async (route) => {
    await route.fetch()
    await route.abort()
  })
  await type(page, screws)
  await press(page, 'scanActions.take')
  await expect(sheet(page).getByRole('alert')).toHaveText(t('scanActions.errors.noAnswerQuantity', { name: screws.name, quantity: 9 }))
})

test('actions on the page that the camera of the phone opened', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const inventory = (await call(page, 'GET', '/api/inventories/')).find(({ uuid }: { uuid: string }) => uuid === made.inventory)
  await page.goto(`/i/${inventory.identifier}/${screws.identifier}`)
  await expect(page).toHaveURL(new RegExp(`/app/articles/${screws.uuid}`))
  const bar = page.getByRole('region', { name: t('scanActions.scanned') })
  // At once, while the page still loads.
  await bar.getByRole('button', { name: t('scanActions.take'), exact: true }).click()
  await expect(page.locator('input[name=quantity]')).toHaveValue('9')
  await expect(results(page)).toHaveCount(1)
  await expectFitsOnPhone(page)
  await bar.getByRole('button', { name: t('scanActions.move'), exact: true }).click()
  await expect(page.getByRole('status').filter({ hasText: screws.name })).toBeVisible()
  await takeScreenshot(page)

  // Without a scan, the page has no actions.
  await page.goto(`/app/articles/${drill.uuid}`)
  await expect(page.locator('input[name=quantity]')).toBeVisible()
  await expect(bar).toHaveCount(0)
})

test.describe('camera', () => {
  type CameraWindow = Window & { showCode: (svg: string | null) => Promise<void> }

  /** A camera that films the code of an entry, or nothing. */
  async function show(page: Page, entry: Entry | null) {
    const svg = entry && (await writeBarcode(entry.identifier, { format: 'QRCode' })).svg
    await page.evaluate((code) => (window as unknown as CameraWindow).showCode(code), svg)
  }

  test.beforeEach(({ page }) => page.addInitScript(() => {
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
  }))

  test('one label counts once, the next one at once, the same one again after a moment', async ({ page }) => {
    await page.goto('/app/codemanagement')
    await button(page, 'manageCodes.scan').click()
    await expect(page.getByText(t('scanner.description'))).toBeVisible()
    await keepSwitch(page).click()
    await show(page, screws)
    await press(page, 'scanActions.take')
    await expect(results(page)).toHaveCount(1)
    await takeScreenshot(page)
    // It stays in front of the camera for longer than the pause after which it would count again.
    await page.waitForTimeout(2500)
    await expect(results(page)).toHaveCount(1)
    await expect(sheet(page)).toHaveCount(0)

    // Without an empty picture in between.
    await show(page, drill)
    await expect(results(page)).toHaveCount(2)
    await show(page, null)
    await page.waitForTimeout(2000)
    await show(page, screws)
    await expect(results(page)).toHaveCount(3)
    await expectFitsOnPhone(page)
    expect([await quantityOf(page, screws), await quantityOf(page, drill)]).toEqual([8, 0])
  })

  test('move with the camera', async ({ page }) => {
    await page.goto('/app/codemanagement')
    await button(page, 'manageCodes.scan').click()
    await expect(page.getByText(t('scanner.description'))).toBeVisible()
    await show(page, drill)
    await press(page, 'scanActions.move')
    await show(page, shelf)
    await expect(results(page).first()).toContainText(t('scanActions.moved', { name: drill.name, place: shelf.name }))
    expect(await parentOf(page, drill)).toBe(shelf.uuid)
    // The label of the place is still there and doesn't open the sheet.
    await page.waitForTimeout(500)
    await expect(sheet(page)).toHaveCount(0)
  })
})
