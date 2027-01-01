import { readFileSync } from 'node:fs'
import { expect, test, type Page } from '@playwright/test'
import { has, hasText, locale, t } from '../support.ts'
import { Fixtures, selectedInventory } from './api.ts'
import { button, expectFitsOnBoth, expectFitsOnPhone, look, picture } from './helpers.ts'

test.skip(!has('src/components/inventory/codes/PrintContentsDialog.tsx'), 'no contents lists')

// Photos in the PDF and labels on tape came later.
const withTape = hasText('printContents.outputs.tape')
const withoutPhotos = withTape ? { images: false } : {}

let fixtures: Fixtures
let area: string
let shelf: string
let box: string
let inner: string
let names: { area: string; shelf: string; box: string; inner: string }

test.beforeEach(async ({ page }) => {
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  fixtures = new Fixtures(page, (await selectedInventory(page)).uuid)
  const id = Date.now()
  names = { area: `Loft ${id}`, shelf: `Board ${id}`, box: `Camping ${id}`, inner: `Cooking ${id}` }
  area = await fixtures.entry(names.area, { type: 'area' })
  shelf = await fixtures.entry(names.shelf, { type: 'shelf', parent: area })
  box = await fixtures.entry(names.box, { type: 'box', parent: shelf })
  inner = await fixtures.entry(names.inner, { type: 'box', parent: box })
  await fixtures.entry(`Stove ${id}`, { parent: inner, quantity: 3 })
})

test.afterEach(() => fixtures.remove())

const dialog = (page: Page) => page.getByRole('dialog')
const submit = (page: Page) => dialog(page).locator('button[type=submit]')

/** Send the open dialog and return what it asked the server for. */
async function print(page: Page, uuid: string) {
  const answer = page.waitForResponse((response) => response.url().endsWith(`/api/entries/${uuid}/contents-pdf/`))
  await submit(page).click()
  const response = await answer
  expect(response.status()).toBe(200)
  expect(response.headers()['content-type']).toBe('application/pdf')
  await expect(dialog(page)).toHaveCount(0)
  return response.request().postDataJSON()
}

/** A field of the dialog. The text of its label has the choices in it, so an exact name finds nothing. */
const choice = (page: Page, key: string) => dialog(page).locator('label').filter({ hasText: new RegExp(`^${t(key)}`) }).getByRole('combobox')
const checkbox = (page: Page, key: string) => dialog(page).getByRole('checkbox', { name: t(key) })
const preview = (page: Page) => dialog(page).getByAltText(t('printContents.preview'))
/** How wide the label in the preview is, in dots. */
const previewWidth = (page: Page) => preview(page).evaluate(async (image: HTMLImageElement) => { await image.decode(); return image.naturalWidth })

async function openDialog(page: Page, name: string) {
  await button(page, 'printContents.action').click()
  await expect(dialog(page)).toContainText(t('printContents.title', { name }))
}

test('print the contents of a box, also of one inside of another', async ({ page }) => {
  for (const [uuid, name] of [[box, names.box], [inner, names.inner]]) {
    await page.goto(`/app/boxes/${uuid}`)
    await openDialog(page, name)
    expect(await print(page, uuid)).toEqual({ size: 'a4', first_level_only: false, lang: locale.slice(0, 2), ...withoutPhotos })
  }
  await openDialog(page, names.inner)
  await choice(page, 'manageCodes.paperSize').selectOption('a5')
  await checkbox(page, 'printContents.firstLevelOnly').check()
  await look(page, 'print-contents')
  await expectFitsOnPhone(page)
  expect(await print(page, inner)).toEqual({ size: 'a5', first_level_only: true, lang: locale.slice(0, 2), ...withoutPhotos })
  await expectFitsOnPhone(page)
})

test('print the contents of an area and of a shelf in it', async ({ page }) => {
  await page.goto(`/app/areas/${area}`)
  await openDialog(page, names.area)
  await print(page, area)

  // The row of a shelf has a button of its own, next to those for opening, renaming and deleting it.
  await look(page, 'print-contents-area')
  await expectFitsOnPhone(page)
  await button(page, 'printContents.shelf', { name: names.shelf }).click()
  await expect(dialog(page)).toContainText(t('printContents.title', { name: names.shelf }))
  await print(page, shelf)
})

test('print the contents on the page of a shelf', async ({ page }) => {
  test.skip(!has('src/routes/inventory/shelf-page.tsx'), 'shelves have no page')
  await page.goto(`/app/shelves/${shelf}`)
  await openDialog(page, names.shelf)
  await print(page, shelf)
  await look(page, 'print-contents-shelf')
  await expectFitsOnPhone(page)
})

test('a failed request shows its error and keeps the dialog', async ({ page }) => {
  await page.goto(`/app/boxes/${box}`)
  await openDialog(page, names.box)
  await page.route('**/contents-pdf/', (route) => route.abort())
  await submit(page).click()
  await expect(dialog(page).getByRole('alert')).toBeVisible()
  await expect(submit(page)).toBeEnabled()
})

test('the PDF has the photos only if they are wanted', async ({ page }) => {
  test.skip(!withTape, 'no photos in the PDF')
  const token = (await page.context().cookies()).find((cookie) => cookie.name === 'csrftoken')?.value ?? ''
  const stored = await page.request.patch(`/api/entries/${inner}/`, {
    multipart: { image: await picture(page, 'pan.jpg', 'teal') }, headers: { 'X-CSRFToken': token, Referer: page.url() },
  })
  expect(stored.ok(), await stored.text()).toBe(true)
  await page.goto(`/app/boxes/${box}`)
  for (const images of [false, true]) {
    await openDialog(page, names.box)
    await expect(checkbox(page, 'printContents.images')).toBeChecked({ checked: false })
    if (images) await checkbox(page, 'printContents.images').check()
    await expectFitsOnBoth(page)
    const answer = page.waitForResponse((response) => response.url().endsWith(`/api/entries/${box}/contents-pdf/`))
    expect(await print(page, box)).toMatchObject({ images })
    expect((await (await answer).body()).includes('/Subtype /Image')).toBe(images)
  }
})

test('a label for tape with the first names of what is in the box', async ({ page }) => {
  test.skip(!withTape, 'no contents on tape')
  await fixtures.entry('Tent with a long name that needs some room on the tape', { parent: box })
  await page.goto(`/app/boxes/${box}`)
  await openDialog(page, names.box)
  await choice(page, 'manageCodes.output').selectOption('tape')
  await expect(dialog(page)).toContainText(t('printContents.tapeDescription'))
  // What is only for paper is gone.
  await expect(choice(page, 'manageCodes.paperSize')).toHaveCount(0)
  await expect(checkbox(page, 'printContents.images')).toHaveCount(0)
  await expect(preview(page)).toBeVisible()
  await look(page, 'print-contents-tape')
  await expectFitsOnBoth(page)

  // Without the name of the box the label is shorter.
  const before = await previewWidth(page)
  await checkbox(page, 'manageCodes.printName').uncheck()
  await expect.poll(() => previewWidth(page)).toBeLessThan(before)
  for (const media of ['tze-24-360', 'tze-18-360', 'tze-12-360', 'tze-9-360']) {
    const shown = page.waitForResponse((response) => response.url().endsWith('/api/codes/label-printer/'))
    await choice(page, 'manageCodes.labelMediaTape').selectOption(media)
    expect((await shown).ok()).toBe(true)
    await expect(preview(page)).toBeVisible()
    await expectFitsOnBoth(page)
  }

  const answer = page.waitForResponse((response) => response.url().endsWith('/api/codes/label-printer/'))
  const saved = page.waitForEvent('download')
  await submit(page).click()
  expect((await answer).request().postDataJSON()).toEqual({
    uuids: [box], media: 'tze-9-360', layout: 'narrow', name: false, content: 'label_code', contents: true,
  })
  const download = await saved
  expect(download.suggestedFilename()).toBe('openinvento-contents.png')
  // The printable part of 9 mm tape is 106 dots high.
  const png = readFileSync(await download.path())
  expect([png.toString('latin1', 1, 4), png.readUInt32BE(20)]).toEqual(['PNG', 106])
  await expect(dialog(page)).toHaveCount(0)

  // The choice stays for the next one.
  await openDialog(page, names.box)
  await expect(choice(page, 'manageCodes.output')).toHaveValue('tape')
  await expect(choice(page, 'manageCodes.labelMediaTape')).toHaveValue('tze-9-360')
})

test('a label for tape on the pages of areas and shelves', async ({ page }) => {
  test.skip(!withTape, 'no contents on tape')
  for (const [url, name] of [[`areas/${area}`, names.area], [`shelves/${shelf}`, names.shelf]]) {
    await page.goto(`/app/${url}`)
    await openDialog(page, name)
    await choice(page, 'manageCodes.output').selectOption('tape')
    await expect(preview(page)).toBeVisible()
    await expectFitsOnBoth(page)
    const saved = page.waitForEvent('download')
    await submit(page).click()
    await saved
    await expect(dialog(page)).toHaveCount(0)
  }
})

test('without the tapes there is only paper, and a failed label shows its error', async ({ page }) => {
  test.skip(!withTape, 'no contents on tape')
  await page.route('**/api/codes/label-printer/options/', (route) => route.abort())
  await page.goto(`/app/boxes/${box}`)
  await openDialog(page, names.box)
  await expect(choice(page, 'manageCodes.output').locator('option')).toHaveText([t('printContents.outputs.paper')])
  await page.unroute('**/api/codes/label-printer/options/')

  await page.reload()
  await openDialog(page, names.box)
  await choice(page, 'manageCodes.output').selectOption('tape')
  await expect(preview(page)).toBeVisible()
  await page.route('**/api/codes/label-printer/', (route) => route.abort())
  await submit(page).click()
  await expect(dialog(page).getByRole('alert')).toBeVisible()
  await expect(submit(page)).toBeEnabled()
})
