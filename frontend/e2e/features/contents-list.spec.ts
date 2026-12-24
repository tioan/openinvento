import { expect, test, type Page } from '@playwright/test'
import { has, locale, t } from '../support.ts'
import { Fixtures, selectedInventory } from './api.ts'
import { button, expectFitsOnPhone, look } from './helpers.ts'

test.skip(!has('src/components/inventory/PrintContentsDialog.tsx'), 'no contents lists')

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

async function openDialog(page: Page, name: string) {
  await button(page, 'printContents.action').click()
  await expect(dialog(page)).toContainText(t('printContents.title', { name }))
}

test('print the contents of a box, also of one inside of another', async ({ page }) => {
  for (const [uuid, name] of [[box, names.box], [inner, names.inner]]) {
    await page.goto(`/app/boxes/${uuid}`)
    await openDialog(page, name)
    expect(await print(page, uuid)).toEqual({ size: 'a4', first_level_only: false, lang: locale.slice(0, 2) })
  }
  await openDialog(page, names.inner)
  await dialog(page).locator('select').selectOption('a5')
  await dialog(page).getByRole('checkbox').check()
  await look(page, 'print-contents')
  await expectFitsOnPhone(page)
  expect(await print(page, inner)).toEqual({ size: 'a5', first_level_only: true, lang: locale.slice(0, 2) })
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
  test.skip(!has('src/routes/inventory/ShelfPage.tsx'), 'shelves have no page')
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
