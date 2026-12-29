import { readFileSync } from 'node:fs'
import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { show, useDrawnCamera } from './camera.ts'
import { button, expectFitsOnBoth, expectFitsOnPhone, look, pickEntry } from './helpers.ts'
import { openPurchases } from './purchases.ts'

test.skip(!has('modules/stocktake/index.ts'), 'no stocktakes')

type Entry = { uuid: string; name: string; identifier: string; parent: string | null; quantity: number }

const api = '/api/stocktake/stocktakes/'

let made: Fixtures
let cellar: Entry
let shelf: Entry
let box: Entry
let screws: Entry
let nails: Entry
let drill: Entry
let attic: Entry
let lamp: Entry

test.beforeEach(async ({ page }) => {
  await page.goto('/app/dashboard')
  made = new Fixtures(page, (await selectedInventory(page)).uuid)
  const create = async (name: string, data: object): Promise<Entry> =>
    call(page, 'GET', `/api/entries/${await made.entry(name, data)}/`)
  cellar = await create('Check cellar', { type: 'area' })
  shelf = await create('Check shelf', { type: 'shelf', parent: cellar.uuid })
  box = await create('Check box', { type: 'box', parent: shelf.uuid })
  screws = await create('Check screws', { parent: box.uuid, quantity: 8 })
  nails = await create('Check nails', { parent: box.uuid, quantity: 1 })
  drill = await create('Check drill', { parent: cellar.uuid, quantity: 1 })
  attic = await create('Check attic', { type: 'area' })
  lamp = await create('Check lamp', { parent: attic.uuid, quantity: 1 })
})
test.afterEach(async ({ page }) => {
  for (const { uuid } of await call(page, 'GET', `${api}?inventory=${made.inventory}`)) await call(page, 'DELETE', `${api}${uuid}/`)
  await made.remove()
})

/** Starts one through the API and opens it. */
async function open(page: Page, place: Entry | null = cellar): Promise<string> {
  const { uuid } = await call(page, 'POST', api, { inventory: made.inventory, place: place?.uuid ?? null })
  await page.goto(`/app/stocktake/${uuid}`)
  await expect(progress(page)).toBeVisible()
  return uuid
}

const progress = (page: Page) => page.locator('[data-progress]')
const expectProgress = (page: Page, value: string) => expect(progress(page)).toHaveAttribute('data-progress', value)
const line = (page: Page, entry: Entry) => page.locator(`[data-line="${entry.uuid}"]`)
const tick = (page: Page, entry: Entry) => line(page, entry).getByRole('button', { name: t('stocktake.tick', { name: entry.name }) }).click()
// The filter is the shared choice of the app once that has sizes, and was a row of buttons of its own before.
const filter = (page: Page, name: string) => (has('src/hooks/use-address-choice.ts')
  ? page.getByRole('group', { name: t('filteredList.label') }).locator(`[data-value=${name}]`)
  : page.locator(`[data-filter=${name}]`)).click()
const lastScan = (page: Page) => page.locator('[data-scan]')
const here = (page: Page) => page.locator('[data-here]')

async function type(page: Page, ...entries: Entry[]) {
  await expect(page.getByRole('textbox', { name: t('barcodeInput.label') })).toBeFocused()
  for (const entry of entries) {
    await page.keyboard.type(entry.identifier)
    await page.keyboard.press('Enter')
  }
}

test('start one for a place, and join the one that is running', async ({ page }) => {
  await page.goto('/app/stocktake')
  await expect(page.getByText(t('stocktake.empty'))).toBeVisible()
  await expectFitsOnBoth(page)
  await look(page, 'stocktake-start')
  await pickEntry(page, 'Check cellar › Check shelf')
  await page.locator('[name=stocktake-name]').fill('Winter')
  await button(page, 'stocktake.start.button').click()
  await expect(page.getByRole('heading', { name: 'Winter', level: 1 })).toBeVisible()
  await expectProgress(page, '0/3')
  await expect(line(page, drill)).toHaveCount(0)

  await page.goto('/app/stocktake')
  await expect(page.getByRole('main').getByRole('link', { name: 'Winter' })).toBeVisible()
  await pickEntry(page, 'Check cellar')
  await button(page, 'stocktake.start.button').click()
  await expect(page.getByText(t('stocktake.start.overlaps'))).toBeVisible()
  await expectFitsOnPhone(page)
  await page.getByRole('link', { name: t('stocktake.start.join', { name: 'Winter' }), exact: true }).click()
  await expectProgress(page, '0/3')

  await page.goto('/app/stocktake')
  await pickEntry(page, 'Check cellar')
  await button(page, 'stocktake.start.button').click()
  await button(page, 'stocktake.start.anyway').click()
  await expectProgress(page, '0/4')
})

test('tick off by hand, take it back, and everything in a box', async ({ page }) => {
  await open(page)
  await tick(page, drill)
  await expectProgress(page, '1/4')
  await expect(line(page, drill)).toHaveCount(0)
  await filter(page, 'found')
  await look(page, 'stocktake-lines')
  await tick(page, drill)
  await expectProgress(page, '0/4')

  await filter(page, 'open')
  await expectFitsOnBoth(page)
  page.once('dialog', (dialog) => dialog.accept())
  await page.locator(`[data-group="${box.uuid}"]`).getByRole('button', { name: t('stocktake.allThere.button') }).click()
  await expectProgress(page, '3/4')
  await filter(page, 'found')
  await expect(line(page, screws)).toContainText(t('stocktake.foundAsPlace'))
})

test('scan where you are and what is there', async ({ page }) => {
  await open(page)
  await button(page, 'stocktake.scan.external').click()
  await type(page, shelf)
  await expect(here(page)).toHaveAttribute('data-here', shelf.uuid)
  await type(page, box)
  await expect(here(page)).toHaveAttribute('data-here', box.uuid)
  await expect(lastScan(page)).toHaveAttribute('data-scan', 'found')
  // Faster than the server answers.
  await type(page, screws, drill)
  await expect(lastScan(page)).toContainText(drill.name)
  await expect(lastScan(page)).toHaveAttribute('data-scan', 'elsewhere')
  await expect(lastScan(page)).toContainText(t('stocktake.belongsTo', { place: cellar.name }))
  await expectProgress(page, '3/4')
  await expectFitsOnPhone(page)

  await type(page, screws)
  await expect(lastScan(page)).toHaveAttribute('data-scan', 'already')
  // It isn't part of this stocktake at all.
  await type(page, lamp)
  await expect(lastScan(page)).toContainText(t('stocktake.unexpected'))
  await expectProgress(page, '3/4')
  await filter(page, 'elsewhere')
  await expect(page.locator('[data-line]')).toHaveCount(2)
  await lastScan(page).getByRole('button', { name: t('stocktake.takeBack'), exact: true }).click()
  await expect(line(page, lamp)).toHaveCount(0)
  // The click gave the focus back to the field.
  await type(page, nails)
  await expectProgress(page, '4/4')
  await button(page, 'stocktake.scan.leave', { place: box.name }).click()
  await expect(here(page)).toHaveAttribute('data-here', '')
})

const inCard = (page: Page, key: string, options = {}) => lastScan(page).getByRole('button', { name: t(key, options), exact: true })
const stored = (page: Page, entry: Entry): Promise<Entry> => call(page, 'GET', `/api/entries/${entry.uuid}/`)
const group = (page: Page, place: Entry) => page.locator(`[data-group="${place.uuid}"]`)

test('move what lies in the wrong place, and undo it', async ({ page }) => {
  await open(page)
  await button(page, 'stocktake.scan.external').click()
  await type(page, box, drill)
  await inCard(page, 'stocktake.move.here', { place: box.name }).click()
  await expect(lastScan(page).locator('[data-moved]')).toContainText(t('stocktake.move.done', { from: cellar.name, to: box.name }))
  await expect(lastScan(page)).toHaveAttribute('data-scan', 'found')
  // It can't be taken back before the move is undone.
  await expect(inCard(page, 'stocktake.takeBack')).toHaveCount(0)
  await expectFitsOnPhone(page)
  await filter(page, 'found')
  await expect(group(page, box).locator(`[data-line="${drill.uuid}"]`)).toBeVisible()
  await tick(page, drill)
  await expect(page.getByRole('alert')).toContainText(t('stocktake.errors.stocktake_undo_first'))

  await inCard(page, 'stocktake.move.undo').click()
  await expect(group(page, cellar).locator(`[data-line="${drill.uuid}"]`)).toBeVisible()
  await expect(inCard(page, 'stocktake.move.here', { place: box.name })).toBeVisible()
  expect((await stored(page, drill)).parent).toBe(cellar.uuid)
})

test('move everything that is scanned, but no boxes', async ({ page }) => {
  const chest = await call(page, 'GET', `/api/entries/${await made.entry('Check chest', { type: 'box', parent: attic.uuid })}/`)
  await open(page)
  await button(page, 'stocktake.scan.external').click()
  await page.getByRole('switch').click()
  await type(page, shelf, chest)
  await expect(inCard(page, 'stocktake.move.here', { place: shelf.name })).toBeVisible()
  await type(page, drill, lamp)
  await expect(lastScan(page).locator('[data-moved]')).toContainText(t('stocktake.move.done', { from: attic.name, to: chest.name }))
  for (const entry of [drill, lamp]) expect((await stored(page, entry)).parent).toBe(chest.uuid)
  expect((await stored(page, chest)).parent).toBe(attic.uuid)
  // What was moved before is asked about: it may be a second pile of the same.
  await type(page, box, lamp)
  await expect(inCard(page, 'stocktake.move.here', { place: box.name })).toBeVisible()
  await expectFitsOnBoth(page)
  // Deleting the chest would delete them too, and the fixtures delete each entry themselves.
  for (const [entry, parent] of [[drill, cellar], [lamp, attic]]) await call(page, 'POST', `/api/entries/${entry.uuid}/move/`, { parent: parent.uuid })
})

test('count what is there, and correct it', async ({ page }) => {
  await open(page)
  await button(page, 'stocktake.scan.external').click()
  await type(page, box, screws)
  await expectFitsOnPhone(page)
  await inCard(page, 'stocktake.count.right', { count: 8 }).click()
  await expect(lastScan(page).locator('[data-counted="8"]')).toBeVisible()
  await inCard(page, 'stocktake.count.again').click()
  await lastScan(page).getByRole('spinbutton').fill('6')
  await page.keyboard.press('Enter')
  await expect(lastScan(page)).toContainText(t('stocktake.count.done', { counted: 6, expected: 8 }))
  expect((await stored(page, screws)).quantity).toBe(6)
  // The next code goes into the field for codes again. Nobody is asked for the number of a single thing.
  await type(page, nails)
  await expect(lastScan(page)).toContainText(nails.name)
  await expect(lastScan(page).getByRole('spinbutton')).toHaveCount(0)
  await expect(inCard(page, 'stocktake.count.open')).toBeVisible()

  await filter(page, 'found')
  await line(page, screws).getByRole('button', { name: t('stocktake.correct', { name: screws.name }) }).click()
  await expectFitsOnPhone(page)
  await line(page, screws).getByRole('button', { name: t('stocktake.count.undo') }).click()
  await filter(page, 'uncounted')
  await expect(page.locator('[data-line]')).toHaveCount(1)
  await expect(line(page, screws).getByRole('spinbutton')).toBeVisible()
  expect((await stored(page, screws)).quantity).toBe(8)
})

test('somebody else has counted, or the stock has changed', async ({ page }) => {
  const uuid = await open(page)
  await tick(page, screws)
  await filter(page, 'uncounted')
  const right = (count: number) => line(page, screws).getByRole('button', { name: t('stocktake.count.right', { count }), exact: true })
  await expect(right(8)).toBeVisible()
  await call(page, 'POST', `/api/entries/${screws.uuid}/stock/`, { change: -1 })
  await right(8).click()
  await expect(line(page, screws).getByRole('alert')).toContainText(t('stocktake.errors.stocktake_stock_changed_other', { count: 7 }))
  await expect(right(7)).toBeVisible()

  await call(page, 'POST', `${api}${uuid}/count/`, { entry: screws.uuid, counted: 5 })
  await line(page, screws).getByRole('spinbutton').fill('2')
  await line(page, screws).getByRole('button', { name: t('stocktake.save') }).click()
  await expect(line(page, screws).getByRole('alert')).toBeVisible()
  await expectFitsOnPhone(page)
  await line(page, screws).getByRole('button', { name: t('stocktake.count.add', { sum: 7 }) }).click()
  // It stays there to be corrected, although it is counted now.
  await expect(line(page, screws).locator('[data-counted="7"]')).toBeVisible()
  expect((await stored(page, screws)).quantity).toBe(7)
})

test('which recorded pieces are missing, and one that is there after all', async ({ page }) => {
  await call(page, 'POST', `/api/entries/${drill.uuid}/pieces/`, { pieces: ['SN-1', 'SN-2'].map((serial_number) => ({ serial_number })), raise_stock: true })
  await open(page)
  await button(page, 'stocktake.scan.external').click()
  await type(page, drill)
  await lastScan(page).getByRole('spinbutton').fill('1')
  await page.keyboard.press('Enter')
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('checkbox', { name: 'SN-2' }).check()
  await dialog.getByRole('button', { name: t('articles.pieces.save'), exact: true }).click()
  await expect(lastScan(page).locator('[data-counted="1"]')).toBeVisible()
  await type(page, { ...drill, identifier: 'SN-2' })
  await expect(lastScan(page)).toContainText(t('stocktake.piece.gone', { number: 'SN-2' }))
  await inCard(page, 'stocktake.piece.back').click()
  await expect(lastScan(page).locator('[data-counted="2"]')).toBeVisible()
  await expect(inCard(page, 'stocktake.piece.back')).toHaveCount(0)
})

const dialog = (page: Page) => page.getByRole('dialog')
const choose = async (page: Page, ...entries: Entry[]) => {
  for (const { name } of entries) await dialog(page).getByRole('checkbox', { name }).check()
}
const correct = (page: Page, entry: Entry) => line(page, entry).getByRole('button', { name: t('stocktake.correct', { name: entry.name }) }).click()

test('move what is missing or give it up, and take both back', async ({ page }) => {
  await open(page)
  await button(page, 'stocktake.finish.open').click()
  await expect(dialog(page).getByRole('checkbox')).toHaveCount(5)
  await choose(page, drill)
  await pickEntry(page, attic.name)
  await button(page, 'stocktake.missing.move_one', { count: 1 }).click()
  // It is still missing, only somewhere else.
  await expect(dialog(page).getByRole('listitem').filter({ hasText: drill.name })).toContainText(attic.name)
  await expect(dialog(page).getByRole('listitem')).toHaveCount(4)
  await dialog(page).getByRole('checkbox', { name: t('stocktake.missing.all') }).check()
  // Boxes can't be given up.
  await expect(button(page, 'stocktake.missing.lost_other', { count: 3 })).toBeVisible()
  await expectFitsOnBoth(page)
  await dialog(page).getByRole('checkbox', { name: t('stocktake.missing.all') }).uncheck()
  await choose(page, screws, nails)
  page.once('dialog', (question) => question.accept())
  await button(page, 'stocktake.missing.lost_other', { count: 2 }).click()
  await expect(dialog(page).locator('[data-lost="2"]')).toBeVisible()
  await expect(dialog(page).getByRole('listitem')).toHaveCount(2)
  await expectFitsOnPhone(page)
  for (const entry of [screws, nails]) expect((await stored(page, entry)).quantity).toBe(0)
  await button(page, 'stocktake.finish.goOn').click()

  await filter(page, 'lost')
  await expect(page.locator('[data-line]')).toHaveCount(2)
  await correct(page, screws)
  await expectFitsOnPhone(page)
  await line(page, screws).getByRole('button', { name: t('stocktake.lost.undo') }).click()
  await expect(line(page, screws)).toHaveAttribute('data-state', 'open')
  expect((await stored(page, screws)).quantity).toBe(8)
  await filter(page, 'open')
  await correct(page, drill)
  await line(page, drill).getByRole('button', { name: t('stocktake.move.undo') }).click()
  await expect(group(page, cellar).locator(`[data-line="${drill.uuid}"]`)).toBeVisible()
  expect((await stored(page, drill)).parent).toBe(cellar.uuid)
  // Neither ticks it off.
  await expectProgress(page, '0/4')
  await expect(line(page, drill)).toHaveAttribute('data-state', 'open')

  await button(page, 'stocktake.finish.open').click()
  await button(page, 'stocktake.finish.button').click()
  await expect(page.getByRole('status')).toContainText(t('stocktake.lostCount_one', { count: 1 }))
  const download = page.waitForEvent('download')
  await button(page, 'stocktake.download').click()
  const file = await (await download).path()
  expect(readFileSync(file, 'utf8').split('\r\n').find((row) => row.startsWith(nails.name))).toContain(',lost,')
})

test('what was given up is there after all', async ({ page }) => {
  const uuid = await open(page)
  await call(page, 'POST', `${api}${uuid}/missing/lost/`, { entries: [screws.uuid] })
  await button(page, 'stocktake.scan.external').click()
  await type(page, screws)
  await expect(lastScan(page).locator('[data-lost="8"]')).toBeVisible()
  // The number is asked once the stock is back.
  await expect(lastScan(page).getByRole('spinbutton')).toHaveCount(0)
  await expectFitsOnPhone(page)
  await inCard(page, 'stocktake.lost.isThere').click()
  await inCard(page, 'stocktake.count.right', { count: 8 }).click()
  await expect(lastScan(page).locator('[data-counted="8"]')).toBeVisible()
  expect((await stored(page, screws)).quantity).toBe(8)
})

test('somebody finds it while it is given up', async ({ page }) => {
  const uuid = await open(page)
  await button(page, 'stocktake.finish.open').click()
  await choose(page, drill, nails)
  await call(page, 'POST', `${api}${uuid}/found/`, { entries: [drill.uuid] })
  page.once('dialog', (question) => question.accept())
  await dialog(page).getByRole('button', { name: t('stocktake.missing.lost_other', { count: 2 }) }).click()
  await expect(dialog(page).getByRole('status')).toContainText(t('stocktake.missing.skipped_one', { count: 1 }))
  await expect(dialog(page).locator('[data-lost="1"]')).toBeVisible()
  expect((await stored(page, drill)).quantity).toBe(1)
})

test('the purchases record what is lost', async ({ page }) => {
  test.skip(!has('modules/purchases/DisposalDialog.tsx'), 'no disposals')
  await openPurchases(page)
  await open(page)
  await button(page, 'stocktake.finish.open').click()
  await choose(page, drill)
  page.once('dialog', async (question) => {
    expect(question.message()).toContain(t('stocktake.missing.lostRecorded'))
    await question.accept()
  })
  await button(page, 'stocktake.missing.lost_one', { count: 1 }).click()
  await expect(dialog(page).locator('[data-lost="1"]')).toBeVisible()
  // Other tests leave disposals of their own in this inventory.
  const disposals = async () => (await call(page, 'GET', `/api/purchases/inventories/${made.inventory}/disposals/`)).disposals
    .filter(({ entry }: { entry: string | null }) => entry === drill.uuid)
  expect(await disposals()).toMatchObject([{ reason: 'lost', quantity: 1 }])
  await button(page, 'stocktake.finish.goOn').click()
  await filter(page, 'lost')
  await correct(page, drill)
  await line(page, drill).getByRole('button', { name: t('stocktake.lost.undo') }).click()
  await expect(line(page, drill)).toHaveAttribute('data-state', 'open')
  expect(await disposals()).toHaveLength(0)
})

test('a scan without an answer can be sent again', async ({ page }) => {
  await open(page)
  await button(page, 'stocktake.scan.external').click()
  await page.route('**/found/', (route) => route.abort())
  await type(page, drill)
  await expect(page.getByRole('alert')).toContainText(drill.identifier)
  await expectProgress(page, '0/4')
  await page.unroute('**/found/')
  await page.getByRole('alert').getByRole('button').click()
  await expectProgress(page, '1/4')
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('scan with the camera, also the place to start with', async ({ page }) => {
  await useDrawnCamera(page)
  await page.goto('/app/stocktake')
  await button(page, 'stocktake.start.scan').click()
  await expect(page.getByText(t('scanner.description'))).toBeVisible()
  await show(page, shelf)
  await expect(page.getByRole('combobox', { name: t('stocktake.start.pickPlace') })).toHaveValue('Check cellar › Check shelf')
  await show(page, null)
  await button(page, 'stocktake.start.button').click()
  await expectProgress(page, '0/3')
  await button(page, 'stocktake.scan.camera').click()
  await expect(page.getByText(t('scanner.description'))).toBeVisible()
  await show(page, box)
  await expectProgress(page, '1/3')
  await show(page, screws)
  await expectProgress(page, '2/3')
  await expect(here(page)).toHaveAttribute('data-here', box.uuid)
  await expectFitsOnPhone(page)
})

test('finish, and somebody else still scans', async ({ page, context }) => {
  const uuid = await open(page)
  await tick(page, drill)
  await expectProgress(page, '1/4')
  const other = await context.newPage()
  await other.goto(`/app/stocktake/${uuid}`)
  await button(other, 'stocktake.scan.external').click()

  await button(page, 'stocktake.finish.open').click()
  await expect(page.getByRole('dialog').getByRole('listitem')).toHaveCount(3)
  await expectFitsOnPhone(page)
  await button(page, 'stocktake.finish.button').click()
  await expect(page.getByRole('status').filter({ hasText: '3' })).toBeVisible()
  await expect(page.locator('[data-line]')).toHaveCount(3)
  await expect(page.locator('[data-line]').getByRole('button')).toHaveCount(0)
  await expectFitsOnPhone(page)

  await type(other, screws)
  // The scanner is gone, the result is there.
  await expect(other.getByRole('textbox', { name: t('barcodeInput.label') })).toHaveCount(0)
  await expectProgress(other, '1/4')
})

test('rename and delete it', async ({ page }) => {
  await open(page)
  await button(page, 'stocktake.rename').click()
  await page.locator('[name=stocktake-name]').fill('Spring')
  await button(page, 'stocktake.save').click()
  await expect(page.getByRole('heading', { name: 'Spring', level: 1 })).toBeVisible()
  page.once('dialog', (dialog) => dialog.accept())
  await button(page, 'stocktake.delete').click()
  await expect(page.getByText(t('stocktake.empty'))).toBeVisible()
})

test('when something was last checked, on its page and in the search', async ({ page }) => {
  const card = (part: string) => page.locator(`[data-check=${part}]`)
  await page.goto(`/app/areas/${cellar.uuid}`)
  await expect(card('never')).toBeVisible()
  await expectFitsOnBoth(page)
  await page.getByRole('link', { name: t('stocktake.checks.start') }).click()
  await expect(page.getByRole('combobox', { name: t('stocktake.start.pickPlace') })).toHaveValue(cellar.name)
  await button(page, 'stocktake.start.button').click()
  await tick(page, drill)
  await expectProgress(page, '1/4')
  await page.goto(`/app/areas/${cellar.uuid}`)
  await page.getByRole('link', { name: t('stocktake.checks.running') }).click()
  await expectProgress(page, '1/4')
  await button(page, 'stocktake.finish.open').click()
  await button(page, 'stocktake.finish.button').click()
  await expect(page.getByRole('status').filter({ hasText: '3' })).toBeVisible()

  await page.goto(`/app/areas/${cellar.uuid}`)
  await expect(card('checked')).toContainText(cellar.name)
  await page.goto(`/app/articles/${drill.uuid}`)
  await expect(card('checked')).toBeVisible()
  await expectFitsOnPhone(page)
  await page.goto(`/app/articles/${screws.uuid}`)
  await expect(card('missing')).toBeVisible()
  await expect(card('never')).toHaveCount(0)
  await expectFitsOnPhone(page)
  // Nobody has looked for it.
  await page.goto(`/app/articles/${lamp.uuid}`)
  await expect(page.getByRole('heading', { name: lamp.name }).first()).toBeVisible()
  await expect(page.locator('[data-check]')).toHaveCount(0)

  await page.goto('/app/search?q=Check')
  await button(page, 'search.more.title').click()
  await page.getByLabel(t('search.moduleFilters.stocktake.label'), { exact: true }).selectOption('missing')
  const results = page.getByRole('main')
  await expect(results.getByText(screws.name, { exact: true }).first()).toBeVisible()
  await expect(results.getByText(drill.name, { exact: true })).toHaveCount(0)
  await expectFitsOnPhone(page)
})

test('choose when to be reminded', async ({ page }) => {
  await page.goto('/app/inventory-settings')
  await page.getByRole('main').getByRole('button', { name: t('modules.stocktake.name') }).click()
  const field = page.getByLabel(t('modules.stocktake.settings.interval.label'))
  await expect(field).toHaveValue('off')
  await field.selectOption({ label: t('modules.stocktake.settings.interval.options.12') })
  await page.locator('main form button[type=submit]').click()
  await expect(page.locator('main form').getByRole('status')).toHaveText(t('settings.moduleSettings.saved'))
  await expectFitsOnBoth(page)
  await call(page, 'PATCH', `/api/modules/stocktake/settings/${made.inventory}/`, { interval: 'off' })
})
