import { readFileSync } from 'node:fs'
import { inflateRawSync } from 'node:zlib'
import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { button, createArticle, expectFitsOnPhone, takeScreenshot } from './helpers.ts'
import { card, field, line, money, openPurchases, price } from './purchases.ts'

test.skip(!has('modules/purchases/EntryValueCard.tsx'), 'purchases do not know what things are worth')
test.describe.configure({ mode: 'serial' })

const valueCard = (page: Page) => page.locator('section[aria-labelledby^=value-]')
const note = (kind: string, count: number) => t(`purchases.value.notes.${kind}_${count === 1 ? 'one' : 'other'}`, { count })
const id = Date.now()
const lamp = `Lamp ${id}`

/** Record a purchase of pieces that are in the stock of the open article already. */
async function buy(page: Page, amount: number, quantity: number, postage = 0) {
  await card(page).getByRole('button', { name: t('purchases.record') }).click()
  const dialog = page.getByRole('dialog')
  await field(dialog, 'purchases.fields.shop').fill('Example Shop')
  await field(dialog, 'purchases.line.kind').selectOption('document')
  await field(dialog, 'purchases.line.quantity').fill(String(quantity))
  await price(line(dialog, 1)).fill(String(amount))
  if (postage) await field(dialog, 'purchases.fields.postage', { currency: 'EUR' }).fill(String(postage))
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
}

test('the value of an article follows its purchases and its quantity', async ({ page }) => {
  await openPurchases(page)
  await createArticle(page, lamp, 3)
  await expect(valueCard(page)).toContainText(t('purchases.value.article.noPrice'))
  await buy(page, 20, 1, 4)
  // One piece is known to have cost 24, the other two count with it.
  await expect(valueCard(page)).toContainText(money(72))
  await expect(valueCard(page)).toContainText(t('purchases.value.article.each_other', { count: 3, price: money(24) }))
  await expect(valueCard(page)).toContainText(t('purchases.value.article.estimated_one', { count: 1 }))
  await buy(page, 36, 2)
  await expect(valueCard(page)).toContainText(money(60))
  await expect(valueCard(page)).not.toContainText(t('purchases.value.article.estimated_other', { count: 3 }))
  await expectFitsOnPhone(page)
})

test('a replacement value is kept apart and can be removed', async ({ page }) => {
  await page.goto('/app/areas')
  await page.getByRole('heading', { name: 'Garage', exact: true }).click()
  await page.getByRole('heading', { name: lamp, exact: true }).click()
  await button(page, 'purchases.value.addReplacement').click()
  const dialog = page.getByRole('dialog')
  await field(dialog, 'purchases.value.forOnePiece').fill('35.5')
  await expectFitsOnPhone(page)
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  await expect(valueCard(page)).toContainText(money(106.5))
  await expect(valueCard(page)).toContainText(money(60))
  await page.reload()
  await expect(valueCard(page)).toContainText(money(106.5))

  await button(page, 'purchases.value.editReplacement').click()
  await expect(field(dialog, 'purchases.value.forOnePiece')).toHaveValue('35.50')
  await dialog.getByRole('button', { name: t('purchases.line.remove'), exact: true }).click()
  await expect(dialog).toHaveCount(0)
  await expect(valueCard(page)).not.toContainText(money(106.5))
  await expect(button(page, 'purchases.value.addReplacement')).toBeVisible()
})

test('areas, the dashboard and the overview add up and lead to what is missing', async ({ page }) => {
  const unpriced = `Mystery ${id}`
  await createArticle(page, unpriced, 1)
  await page.goto('/app/areas')
  await page.getByRole('heading', { name: 'Garage', exact: true }).click()
  await expect(valueCard(page).getByRole('link').first()).toBeVisible()
  await expectFitsOnPhone(page)
  const missing = valueCard(page).getByRole('link', { name: /\d/ }).first()
  const label = await missing.textContent()
  await missing.click()
  await expect(page.getByRole('heading', { level: 2, name: `${label} (Garage)` })).toBeVisible()
  await expect(page.getByRole('main')).toContainText(t('purchases.value.noteHints.without_price'))
  // The way back stays with the inventory of the note, whichever is selected.
  await expect(page.getByRole('link', { name: t('purchases.value.toOverview') })).toHaveAttribute('href', /view=value&inventory=[0-9a-f-]{36}$/)
  await expectFitsOnPhone(page)
  // Other tests leave articles without a price here too, so it can be on a later page.
  const more = page.getByRole('main').getByRole('button')
  const found = page.getByRole('link', { name: unpriced })
  const listed = page.getByRole('main').getByRole('listitem')
  while (!await found.count() && await more.count()) {
    const before = await listed.count()
    await more.last().click()
    await expect.poll(() => listed.count()).toBeGreaterThan(before)
  }
  await found.click()
  await expect(valueCard(page)).toContainText(t('purchases.value.article.noPrice'))

  await page.goto('/app/dashboard')
  const dashboard = page.locator('section[aria-labelledby=dashboard-value]')
  await expect(dashboard).toBeVisible()
  const total = await dashboard.locator('dd').first().textContent()
  await expectFitsOnPhone(page)
  await dashboard.getByRole('link', { name: t('purchases.value.byArea'), exact: true }).click()
  await expect(page.getByRole('main').locator('dd').first()).toHaveText(total!)
  await expect(page.getByRole('list', { name: t('purchases.value.byArea') }).getByRole('link', { name: 'Garage', exact: true })).toBeVisible()
  await expectFitsOnPhone(page)
  expect(note('without_price', 2)).toContain('2')
})

test('members without access see no value anywhere', async ({ page }) => {
  // The answer of the server for them, which the backend tests check.
  await page.route('**/api/purchases/inventories/*/', async (route) => {
    const response = await route.fetch()
    const { inventory } = await response.json()
    await route.fulfill({ response, json: { inventory, set_up: true, can_see: false, can_record: false, is_owner: false, can_take_over: false, can_name_owner: false } })
  })
  await page.route('**/api/purchases/entries/*/value/', async (route) => {
    const response = await route.fetch()
    const { inventory } = await response.json()
    await route.fulfill({ response, json: { inventory, set_up: true, can_see: false, can_record: false, is_owner: false, can_take_over: false, can_name_owner: false } })
  })
  const answered = page.waitForResponse('**/api/purchases/inventories/*/')
  await page.goto('/app/dashboard')
  await answered
  await expect(page.getByRole('heading', { name: t('dashboard.quickActions') })).toBeVisible()
  await expect(page.locator('section[aria-labelledby=dashboard-value]')).toHaveCount(0)
  await page.goto('/app/purchases?view=value')
  await expect(page.getByRole('main')).toContainText(t('purchases.noAccess'))
  const entry = page.waitForResponse('**/api/purchases/entries/*/value/')
  await page.goto('/app/areas')
  await page.getByRole('heading', { name: 'Garage', exact: true }).click()
  await entry
  await expect(valueCard(page)).toHaveCount(0)
})

/** The text of a file in a ZIP archive, without a package for it. */
function readFromZip(path: string, name: string) {
  const zip = readFileSync(path)
  let at = zip.readUInt32LE(zip.lastIndexOf(Buffer.from('PK\x05\x06', 'latin1')) + 16)
  while (zip.readUInt32LE(at) === 0x02014b50) {
    const [nameLength, extraLength, commentLength] = [28, 30, 32].map((offset) => zip.readUInt16LE(at + offset))
    if (zip.toString('utf8', at + 46, at + 46 + nameLength) === name) {
      const start = zip.readUInt32LE(at + 42)
      const data = start + 30 + zip.readUInt16LE(start + 26) + zip.readUInt16LE(start + 28)
      return inflateRawSync(zip.subarray(data, data + zip.readUInt32LE(at + 20))).toString('utf8')
    }
    at += 46 + nameLength + extraLength + commentLength
  }
  throw new Error(`${name} is not in the archive`)
}

test('the export has the value of the articles', async ({ page }) => {
  test.skip(!has('../backend/modules/purchases/exports.py'), 'the export has no values')
  await page.goto('/app/inventory-settings/data')
  const download = page.waitForEvent('download')
  await button(page, 'settings.inventory.exportCsv').click()
  const [header, ...rows] = readFromZip(await (await download).path(), 'entries.csv').split('\r\n')
  expect(header).toContain('purchase_value,value_currency,purchase_value_basis,replacement_value,replacement_value_currency')
  expect(rows.find((row) => row.includes(lamp))).toMatch(/,60\.00,EUR,average,,$/)
})

test('sums in two currencies stay on the right on a phone', async ({ page }) => {
  const totals = (name: string, currencies: string[]) => ({
    uuid: `00000000-0000-4000-8000-0000000000${name.length}`, name, articles: 3, replacement: [],
    purchase: currencies.map((currency) => ({ currency, amount: '12345.00' })),
    notes: { without_price: 3, at_least: 0, estimated: 0, without_shares: 0, without_replacement: 0 },
  })
  await page.route('**/api/purchases/inventories/*/value/', (route) => route.fulfill({ json: {
    total: totals('', ['EUR', 'USD']), areas: [totals('Attic', ['EUR', 'USD']), totals('Garden', ['EUR'])], elsewhere: { ...totals('', []), articles: 0 },
  } }))
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/app/purchases?view=value')
  const rows = page.getByRole('list', { name: t('purchases.value.byArea') }).getByRole('listitem')
  await expect(rows).toHaveCount(2)
  await takeScreenshot(page)
  const gaps = await rows.evaluateAll((items) => items.map((item) => item.getBoundingClientRect().right - item.lastElementChild!.getBoundingClientRect().right))
  expect(Math.abs(gaps[0] - gaps[1])).toBeLessThan(1)
})

test('a page of articles that failed can be loaded again', async ({ page }) => {
  let failures = 0
  const article = (number: number) => ({ uuid: `00000000-0000-4000-8000-00000000000${number}`, name: `Example ${number}`, quantity: 1, place: [] })
  await page.route('**/value/articles/**', async (route) => {
    const second = new URL(route.request().url()).searchParams.get('page') === '2'
    if (second && failures++ === 0) return route.fulfill({ status: 500, json: {} })
    return route.fulfill({ json: { count: 2, page: second ? 2 : 1, pages: 2, entry_name: '', articles: [article(second ? 2 : 1)] } })
  })
  await page.goto('/app/purchases?note=without_price&inventory=00000000-0000-4000-8000-000000000000')
  const more = page.getByRole('button', { name: t('purchases.showMore', { shown: 1, count: 2 }) })
  await more.click()
  await expect(page.getByRole('main').getByRole('alert')).toBeVisible()
  await more.click()
  await expect(page.getByRole('link', { name: 'Example 2' })).toBeVisible()
  await expect(page.getByRole('main').getByRole('alert')).toHaveCount(0)
})
