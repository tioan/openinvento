import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { show, useDrawnCamera } from './camera.ts'
import { button, expectFitsOnBoth, expectFitsOnPhone, pickEntry } from './helpers.ts'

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
const tick = (page: Page, entry: Entry) => line(page, entry).getByRole('button').click()
const filter = (page: Page, name: string) => page.locator(`[data-filter=${name}]`).click()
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
  await lastScan(page).getByRole('button').click()
  await expect(line(page, lamp)).toHaveCount(0)
  // The click gave the focus back to the field.
  await type(page, nails)
  await expectProgress(page, '4/4')
  await button(page, 'stocktake.scan.leave', { place: box.name }).click()
  await expect(here(page)).toHaveAttribute('data-here', '')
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
  await expect(page.getByRole('combobox')).toHaveValue('Check cellar › Check shelf')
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
