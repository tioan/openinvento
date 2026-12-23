import { readFileSync } from 'node:fs'
import { expect, test, type Locator, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { call } from './api.ts'
import { button, expectFitsOnPhone, picture } from './helpers.ts'
import { field, line, money, openPurchases, price, total } from './purchases.ts'

test.skip(!has('modules/purchases/ChangeList.tsx'), 'no commercial purchases')
test.describe.configure({ mode: 'serial' })

const id = Date.now()
const shop = `Example Tools ${id}`
const drill = `Drill ${id}`
let inventory = ''

// Its own inventory, so the other tests keep private purchases.
test.beforeEach(async ({ page }) => {
  if (!inventory) {
    await page.goto('/app/dashboard')
    inventory = (await call(page, 'POST', '/api/inventories/', { name: `Company ${id}` })).uuid
  }
  await page.addInitScript((uuid) => localStorage.setItem('selectedInventoryUuid', uuid), inventory)
})

const changes = (part: Page | Locator) => part.getByRole('list', { name: t('purchases.changes.title'), exact: true }).locator(':scope > li')
const action = (name: string) => t(`purchases.changes.actions.${name}`)
const changesLink = (page: Page) => page.getByRole('link', { name: t('purchases.changes.title'), exact: true })
const row = (page: Page) => page.getByRole('main').getByRole('button').filter({ hasText: shop })

async function switchTo(page: Page, kind: 'private' | 'commercial') {
  await page.goto('/app/inventory-settings/purchases')
  const select = field(page.getByRole('main'), 'purchases.settings.kind')
  page.once('dialog', (question) => {
    expect(question.message()).toBe(t(`purchases.settings.kindConfirm.${kind}`))
    void question.accept()
  })
  await select.selectOption(kind)
  await expect(select).toBeEnabled()
  await expect(select).toHaveValue(kind)
  await expect(page.getByRole('main')).toContainText(t(`purchases.settings.kindHints.${kind}`))
}

async function open(page: Page) {
  await page.goto('/app/purchases')
  await row(page).click()
  await expect(page.getByRole('heading', { name: shop })).toBeVisible()
}

test('private purchases have no fields for companies', async ({ page }) => {
  await openPurchases(page)
  await expect(changesLink(page)).toHaveCount(0)
  await button(page, 'purchases.record').click()
  const dialog = page.getByRole('dialog')
  await price(line(dialog, 1)).fill('10')
  await field(dialog, 'purchases.fields.postage', { currency: 'EUR' }).fill('5')
  for (const key of ['purchases.fields.invoiceNumber', 'purchases.fields.invoiceDate', 'purchases.tax.rate']) {
    await expect(dialog.getByText(t(key))).toHaveCount(0)
  }
  await expect(dialog.getByText(t('purchases.tax.net', { currency: 'EUR' }))).toHaveCount(0)
  await page.goto('/app/purchases?view=export')
  await expect(button(page, 'purchases.export.zip')).toBeVisible()
  await expect(page.getByText(t('purchases.export.cancelled'))).toHaveCount(0)
})

test('the switch to commercial asks first', async ({ page }) => {
  await page.goto('/app/inventory-settings/purchases')
  const select = field(page.getByRole('main'), 'purchases.settings.kind')
  page.once('dialog', (question) => void question.dismiss())
  await select.selectOption('commercial')
  await expect(select).toHaveValue('private')
  await switchTo(page, 'commercial')
  await expectFitsOnPhone(page)
})

test('record an invoice with net amounts and tax rates', async ({ page }) => {
  await openPurchases(page)
  await button(page, 'purchases.record').click()
  const dialog = page.getByRole('dialog')
  const first = line(dialog, 1)
  await field(dialog, 'purchases.fields.shop').fill(shop)
  await field(dialog, 'purchases.fields.date').fill('2026-03-01')
  await field(dialog, 'purchases.fields.invoiceNumber').fill(`R-${id}`)
  await field(dialog, 'purchases.fields.invoiceDate').fill('2026-03-02')
  await field(first, 'purchases.line.name').fill(drill)
  await field(first, 'purchases.line.quantity').fill('2')

  // The missing one of the three is suggested, and nothing is changed without asking.
  const net = field(first, 'purchases.tax.net', { currency: 'EUR' })
  const rate = field(first, 'purchases.tax.rate')
  await price(first).fill('119')
  await rate.fill('19')
  await expect(net).toHaveValue('')
  await first.getByRole('button', { name: t('purchases.tax.use', { value: money(100) }), exact: true }).click()
  await expect(net).toHaveValue('100.00')
  await net.fill('90')
  await expect(first).toContainText(t('purchases.tax.mismatch', { value: money(107.1) }))
  await expect(price(first)).toHaveValue('119')
  await net.fill('100')
  await expect(first.getByRole('status')).toHaveCount(0)

  await field(dialog, 'purchases.fields.postage', { currency: 'EUR' }).fill('11.9')
  await field(dialog, 'purchases.tax.rateFor', { label: t('purchases.postage') }).fill('19')
  await dialog.getByRole('button', { name: t('purchases.tax.use', { value: money(10) }), exact: true }).click()
  await dialog.locator('input[type=file]').setInputFiles(await picture(page, 'invoice.jpg', 'white', 300, 400))
  await expectFitsOnPhone(page)
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)

  const main = page.getByRole('main')
  await expect(main.getByRole('heading', { name: shop })).toBeVisible()
  await expect(main).toContainText(total(130.9))
  await expect(main).toContainText(`R-${id}`)
  await expect(main).toContainText(`${t('purchases.tax.netOf', { net: money(100) })}, ${t('purchases.tax.rateOf', { rate: 19 })}`)
  await expect(changes(main).filter({ hasText: action('recorded') })).toHaveCount(1)
  await expect(changes(main).filter({ hasText: action('receipt_added') })).toHaveCount(1)
  await expectFitsOnPhone(page)
  await page.goto('/app/purchases')
  await page.getByRole('searchbox', { name: t('purchases.search') }).fill(`r-${id}`)
  await expect(row(page)).toHaveCount(1)
})

test('a change is recorded with the values before and after', async ({ page }) => {
  await open(page)
  const main = page.getByRole('main')
  await button(page, 'purchases.edit').click()
  await field(main, 'purchases.fields.invoiceNumber').fill(`R-${id}-B`)
  await expectFitsOnPhone(page)
  await button(page, 'purchases.save').click()
  const changed = changes(main).filter({ hasText: action('changed') })
  await expect(changed).toContainText(t('purchases.changes.fields.invoice_number'))
  await expect(changed).toContainText(t('purchases.changes.fromTo', { before: `R-${id}`, after: `R-${id}-B` }))
  await expect(changed.getByRole('definition')).toHaveCount(1)
})

test('a receipt is marked instead of deleted', async ({ page }) => {
  await open(page)
  const name = t('purchases.receipts.number', { number: 1 })
  const receipts = page.locator('section[aria-labelledby=purchase-receipts]')
  await expect(button(page, 'purchases.receipts.delete', { name })).toHaveCount(0)
  await button(page, 'purchases.receipts.replaceName', { name }).click()
  await expect(receipts).toContainText(t('purchases.receipts.replaced'))
  await expect(button(page, 'purchases.receipts.restoreName', { name })).toBeVisible()
  await expect(changes(page).filter({ hasText: action('receipt_marked') })).toHaveCount(1)
})

/** Choose a file and return its name and content. */
async function download(page: Page, key: string) {
  const started = page.waitForEvent('download')
  await button(page, key).click()
  const file = await started
  return { name: file.suggestedFilename(), content: readFileSync(await file.path()) }
}

const rows = (content: Buffer) => content.toString('utf8').replace(/^\ufeff/, '').trim().split('\r\n')

test('export the purchases as a table and with their receipts', async ({ page }) => {
  await page.goto('/app/purchases')
  await page.getByRole('link', { name: t('purchases.export.title'), exact: true }).click()
  await expect(page.getByRole('heading', { name: t('purchases.export.title'), level: 2 })).toBeVisible()
  const csv = await download(page, 'purchases.export.csv')
  expect(csv.name).toMatch(/^purchases-[\d-]{10}\.csv$/)
  const [header, ...lines] = rows(csv.content)
  expect(header).toContain('invoice_number,invoice_date,currency,article,quantity,amount,amount_with_shares')
  expect(lines).toHaveLength(1)
  expect(lines[0]).toContain(`2026-03-01,${shop},,R-${id}-B,2026-03-02,EUR,${drill},2,119.00,130.90`)

  const zip = await download(page, 'purchases.export.zip')
  expect(zip.name).toMatch(/^purchases-[\d-]{10}\.zip$/)
  // Names are readable in a ZIP file.
  expect(zip.content.toString('latin1')).toContain('purchases.csv')
  expect(zip.content.toString('latin1')).toMatch(/receipts\/receipt-2026-03-01-[0-9a-f]{8}\.jpg/)

  const main = page.getByRole('main')
  await main.getByRole('checkbox', { name: t('purchases.export.period') }).check()
  await field(main, 'purchases.report.from').fill('2026-03-02')
  await expectFitsOnPhone(page)
  expect(rows((await download(page, 'purchases.export.csv')).content)).toHaveLength(1)
  await field(main, 'purchases.report.from').fill('2026-03-01')
  expect(rows((await download(page, 'purchases.export.csv')).content)).toHaveLength(2)
})

test('an export that fails says so', async ({ page }) => {
  await page.route('**/export/?**', (route) => route.fulfill({ status: 500, json: {} }))
  await page.goto('/app/purchases?view=export')
  await button(page, 'purchases.export.zip').click()
  await expect(page.getByRole('main').getByRole('alert')).toHaveText(t('purchases.export.error'))
  await expect(button(page, 'purchases.export.zip')).toBeEnabled()
})

test('a commercial purchase is cancelled with a reason and counts nowhere', async ({ page }) => {
  await open(page)
  const main = page.getByRole('main')
  await expect(button(page, 'purchases.undo')).toHaveCount(0)
  await button(page, 'purchases.cancelled.action').click()
  const dialog = page.getByRole('dialog')
  const confirm = dialog.getByRole('button', { name: t('purchases.cancelled.action'), exact: true })
  // Not without a reason.
  await confirm.click()
  await expect(dialog).toBeVisible()
  await field(dialog, 'purchases.cancelled.reason').fill('Ordered twice')
  await expect(dialog).not.toContainText(t('purchases.remove.onlyRecord'))
  await dialog.getByRole('radio').last().check()
  await expectFitsOnPhone(page)
  await confirm.click()
  await expect(dialog).toHaveCount(0)
  await expect(main.getByRole('status').first()).toContainText('Ordered twice')
  await expect(button(page, 'purchases.edit')).toHaveCount(0)
  await expect(button(page, 'purchases.cancelled.action')).toHaveCount(0)
  await expect(changes(main).first()).toContainText(action('cancelled'))
  await expectFitsOnPhone(page)

  await main.getByRole('link', { name: drill }).click()
  await expect(page.locator('input[name=quantity]')).toHaveValue('0')
  await page.goto('/app/purchases')
  await expect(row(page)).toContainText(t('purchases.cancelled.short'))
  await expectFitsOnPhone(page)
  await changesLink(page).click()
  await expect(changes(page).first()).toContainText(shop)
  await expect(changes(page).last()).toContainText(action('kind'))
  await expectFitsOnPhone(page)

  await page.goto('/app/purchases?view=export')
  expect(rows((await download(page, 'purchases.export.csv')).content)).toHaveLength(1)
  await page.getByRole('main').getByRole('checkbox', { name: t('purchases.export.cancelled') }).check()
  const [header, cancelled] = rows((await download(page, 'purchases.export.csv')).content)
  expect(header).toMatch(/cancelled_on,cancel_reason$/)
  expect(cancelled).toMatch(/,\d{4}-\d\d-\d\d,Ordered twice$/)
})

test('an inventory with commercial purchases stays until they are private again', async ({ page }) => {
  await page.goto('/app/inventory-settings/danger')
  const remove = button(page, 'settings.inventory.deleteInventory')
  page.once('dialog', (question) => void question.accept())
  await remove.click()
  await expect(page.getByText(t('settings.inventory.commercialPurchases'))).toBeVisible()

  // Back in a private inventory, the recorded changes stay, also of a purchase that is deleted now.
  await switchTo(page, 'private')
  await open(page)
  await expect(page.getByRole('main')).not.toContainText(`R-${id}`)
  await button(page, 'purchases.undo').click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: t('purchases.undo'), exact: true }).click()
  await expect(dialog).toHaveCount(0)
  await changesLink(page).click()
  await expect(changes(page).first()).toContainText(action('deleted'))
  await expect(changes(page).first()).toContainText(shop)
  await expect(changes(page).filter({ hasText: action('kind') })).toHaveCount(2)

  await page.goto('/app/inventory-settings/danger')
  page.once('dialog', (question) => void question.accept())
  await remove.click()
  await expect(page).toHaveURL(/\/app\/dashboard$/)
  const left = await (await page.request.get('/api/inventories/')).json()
  expect(left.map(({ uuid }: { uuid: string }) => uuid)).not.toContain(inventory)
})
