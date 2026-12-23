import { readFileSync } from 'node:fs'
import { expect, test, type Page } from '@playwright/test'
import { day, has, locale, t } from '../support.ts'
import { call, selectedInventory } from './api.ts'
import { button, createArticle, expectFitsOnPhone } from './helpers.ts'
import { card, field, line, money, openPurchases, pick, price } from './purchases.ts'

test.skip(!has('modules/purchases/ReportForm.tsx'), 'purchases have no insurance report')
test.describe.configure({ mode: 'serial' })

const id = Date.now()
const drill = `Drill ${id}`
const serial = `SN-${id}`
const german = locale.startsWith('de')
const quantity = (page: Page) => page.locator('input[name=quantity]')

function skipWithoutDisposals() {
  test.skip(!has('modules/purchases/DisposalDialog.tsx'), 'purchases have no disposals')
}

async function openArticle(page: Page, name: string) {
  await page.goto('/app/areas')
  await page.getByRole('heading', { name: 'Garage', exact: true }).click()
  await page.getByRole('heading', { name, exact: true }).click()
  await expect(card(page)).toBeVisible()
}

/** Press a button of the report and return the name and the content of the file. */
async function download(page: Page, key: string) {
  const started = page.waitForEvent('download')
  await button(page, key).click()
  const file = await started
  return { name: file.suggestedFilename(), content: readFileSync(await file.path()) }
}

const rows = (content: Buffer) => content.toString('utf8').replace(/^\ufeff/, '').split('\r\n')

test('the report has the articles with their purchase and value', async ({ page }) => {
  await openPurchases(page)
  await createArticle(page, drill, 3)
  await card(page).getByRole('button', { name: t('purchases.record') }).click()
  const dialog = page.getByRole('dialog')
  await field(dialog, 'purchases.fields.shop').fill('Example Shop')
  await field(dialog, 'purchases.fields.date').fill('2026-03-01')
  await field(dialog, 'purchases.line.kind').selectOption('document')
  await field(dialog, 'purchases.line.quantity').fill('3')
  await price(line(dialog, 1)).fill('300')
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)

  await page.goto('/app/purchases')
  await expect(button(page, 'purchases.record')).toBeVisible()
  await expectFitsOnPhone(page)
  await page.getByRole('link', { name: t('purchases.report.title'), exact: true }).click()
  await expect(page.getByRole('heading', { name: t('purchases.report.title'), level: 2 })).toBeVisible()
  await expectFitsOnPhone(page)

  const pdf = await download(page, 'purchases.report.pdf')
  expect(pdf.name).toMatch(german ? /^versicherungsbericht-[\d-]{10}\.pdf$/ : /^insurance-report-[\d-]{10}\.pdf$/)
  expect(pdf.content.toString('latin1', 0, 5)).toBe('%PDF-')

  const main = page.getByRole('main')
  await field(main, 'purchases.report.area').selectOption({ label: 'Garage' })
  const csv = await download(page, 'purchases.report.csv')
  expect(csv.name).toMatch(/\.csv$/)
  const [header, ...lines] = rows(csv.content)
  expect(header).toContain(german ? 'Bereich,Ort,Artikel' : 'Area,Place,Article')
  expect(lines.find((row) => row.includes(drill))).toMatch(/,2026-03-01 Example Shop,3,100\.00,300\.00,EUR,$/)
})

test('a lowest value leaves articles out, and the replacement value is another report', async ({ page }) => {
  await page.goto('/app/purchases?view=report')
  const main = page.getByRole('main')
  await field(main, 'purchases.report.lowest').fill('300.01')
  const limited = await download(page, 'purchases.report.csv')
  expect(limited.content.toString()).not.toContain(drill)
  expect(limited.content.toString()).toMatch(german ? /Weggelassen: \d+ Artikel unter dem Mindestwert/ : /Left out: \d+ articles? below the lowest value/)

  await field(main, 'purchases.report.lowest').fill('')
  await field(main, 'purchases.report.value').selectOption('replacement')
  const replacement = await download(page, 'purchases.report.csv')
  expect(rows(replacement.content).find((row) => row.includes(drill))).toContain(german ? 'Kein Wiederbeschaffungswert eingetragen' : 'No replacement value entered')
})

test('a report that fails says so', async ({ page }) => {
  await page.route('**/report/?**', (route) => route.fulfill({ status: 500, json: {} }))
  await page.goto('/app/purchases?view=report')
  await button(page, 'purchases.report.pdf').click()
  await expect(page.getByRole('main').getByRole('alert')).toHaveText(t('purchases.report.error'))
  await expect(button(page, 'purchases.report.pdf')).toBeEnabled()
})

test('a stolen piece leaves the stock and keeps its value', async ({ page }) => {
  skipWithoutDisposals()
  await openArticle(page, drill)
  await button(page, 'purchases.disposals.add').click()
  const dialog = page.getByRole('dialog')
  await field(dialog, 'purchases.disposals.reason').selectOption('stolen')
  await field(dialog, 'purchases.line.quantity').fill('2')
  await field(dialog, 'purchases.disposals.recipient').fill('Nobody')
  await field(dialog, 'purchases.fields.note').fill(`Case ${id}`)
  await expectFitsOnPhone(page)
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  await expect(card(page)).toContainText(t('purchases.disposals.value', { amount: money(200) }))
  // The open page knows the new stock, so saving it doesn't bring the pieces back.
  await expect(quantity(page)).toHaveValue('1')
  await expect(page.locator('section[aria-labelledby^=value-]')).toContainText(money(100))
  await expectFitsOnPhone(page)
})

test('what the insurer paid is entered later', async ({ page }) => {
  skipWithoutDisposals()
  await page.goto('/app/purchases?view=disposals')
  const item = page.getByRole('main').getByRole('listitem').filter({ hasText: drill })
  await item.getByRole('button', { name: t('purchases.disposals.changeName', { name: drill }) }).click()
  const dialog = page.getByRole('dialog')
  await expect(field(dialog, 'purchases.disposals.recipient')).toHaveValue('Nobody')
  await expect(dialog.getByLabel(t('purchases.line.quantity'), { exact: true })).toHaveCount(0)
  await field(dialog, 'purchases.disposals.received').fill('150.5')
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  await expect(item).toContainText(t('purchases.disposals.receivedAmount', { amount: money(150.5) }))
  await expect(item).toContainText(t('purchases.disposals.value', { amount: money(200) }))
  await expectFitsOnPhone(page)

  const reason = page.getByRole('main').getByLabel(t('purchases.disposals.reason'), { exact: true })
  await reason.selectOption('lost')
  await expect(item).toHaveCount(0)
  await reason.selectOption('stolen')
  await expect(item).toBeVisible()
})

test('the report lists disposals only if wanted, and names nobody by itself', async ({ page }) => {
  skipWithoutDisposals()
  await page.goto('/app/purchases?view=report')
  await expect(button(page, 'purchases.report.disposalsCsv')).toHaveCount(0)
  await page.getByRole('checkbox', { name: t('purchases.report.disposals') }).check()
  const main = page.getByRole('main')
  await expect(field(main, 'purchases.report.to')).toHaveValue(day(0))
  await expectFitsOnPhone(page)
  const without = await download(page, 'purchases.report.disposalsCsv')
  expect(without.name).toMatch(german ? /^abgaenge-/ : /^disposed-pieces-/)
  expect(rows(without.content).find((row) => row.includes(drill))).toContain(',2,200.00,EUR,,150.50,EUR')
  expect(without.content.toString()).not.toMatch(new RegExp(`Nobody|Case ${id}`))

  await page.getByRole('checkbox', { name: t('purchases.report.notes') }).check()
  const noted = (await download(page, 'purchases.report.disposalsCsv')).content.toString()
  expect(noted).toContain(`Case ${id}`)
  expect(noted).not.toContain('Nobody')
  await page.getByRole('checkbox', { name: t('purchases.report.recipients') }).check()
  expect((await download(page, 'purchases.report.disposalsCsv')).content.toString()).toContain('Nobody')
  expect((await download(page, 'purchases.report.pdf')).content.toString('latin1', 0, 5)).toBe('%PDF-')
})

test('undoing a disposal brings its pieces back', async ({ page }) => {
  skipWithoutDisposals()
  await openArticle(page, drill)
  page.once('dialog', (question) => void question.accept())
  await card(page).getByRole('button', { name: t('purchases.disposals.undoName', { name: drill }) }).click()
  await expect(quantity(page)).toHaveValue('3')
  await expect(card(page)).not.toContainText(t('purchases.disposals.title'))
})

test('a recorded piece is chosen and marked as gone', async ({ page }) => {
  skipWithoutDisposals()
  const saw = `Saw ${id}`
  await createArticle(page, saw, 2)
  const entry = page.url().split('/').at(-1)!.split('?')[0]
  const added = await page.request.post(`/api/entries/${entry}/pieces/`, {
    data: { pieces: [{ serial_number: serial }] },
    headers: { 'X-CSRFToken': (await page.context().cookies()).find(({ name }) => name === 'csrftoken')?.value ?? '', Referer: page.url() },
  })
  expect(added.status(), await added.text()).toBeLessThan(300)

  await page.goto('/app/purchases?view=disposals')
  await button(page, 'purchases.disposals.add').click()
  const dialog = page.getByRole('dialog')
  await pick(page, dialog, 'purchases.line.article', saw)
  await field(dialog, 'purchases.disposals.reason').selectOption('broken')
  await dialog.getByRole('checkbox', { name: serial }).check()
  await expectFitsOnPhone(page)
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  const item = page.getByRole('main').getByRole('listitem').filter({ hasText: saw })
  await expect(item).toContainText(serial)
  await expect(item).toContainText(t('purchases.disposals.valueUnknown'))

  // A piece that is gone with a disposal can't be in another one.
  await openArticle(page, saw)
  await expect(quantity(page)).toHaveValue('1')
  await button(page, 'purchases.disposals.add').click()
  await expect(dialog.getByRole('checkbox', { name: t('purchases.returns.removeStock') })).toBeVisible()
  await expect(dialog.getByRole('checkbox', { name: serial })).toHaveCount(0)
})

test('a sold piece is not offered for a disposal', async ({ page }) => {
  skipWithoutDisposals()
  test.skip(!has('../backend/modules/sold.py'), 'purchases do not know what was sold')
  const radio = `Radio ${id}`
  await createArticle(page, radio, 2)
  const entry = page.url().split('/').at(-1)!.split('?')[0]
  const { uuid } = await selectedInventory(page)
  await call(page, 'POST', `/api/entries/${entry}/pieces/`, { pieces: [{ serial_number: `R1-${id}` }, { serial_number: `R2-${id}` }] })
  const pieces: { uuid: string; serial_number: string }[] = (await call(page, 'GET', `/api/purchases/entries/${entry}/`)).pieces
  await call(page, 'PATCH', `/api/sales/inventories/${uuid}/`, { currency: 'EUR' })
  await call(page, 'PUT', `/api/sales/entries/${entry}/`, { price: '5' })
  const sold = pieces.find(({ serial_number }) => serial_number === `R1-${id}`)!
  await call(page, 'POST', `/api/sales/entries/${entry}/sell/`, { quantity: 1, price: '5', pieces: [sold.uuid] })

  await openArticle(page, radio)
  await button(page, 'purchases.disposals.add').click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('checkbox', { name: `R2-${id}` })).toBeVisible()
  await expect(dialog.getByRole('checkbox', { name: `R1-${id}` })).toHaveCount(0)
})

test('members who may not see purchases get neither report nor disposals', async ({ page }) => {
  // The answer of the server for them, which the backend tests check.
  await page.route('**/api/purchases/inventories/*/', async (route) => {
    const response = await route.fetch()
    const { inventory } = await response.json()
    await route.fulfill({ response, json: { inventory, set_up: true, can_see: false, can_record: false, is_owner: false, can_take_over: false, can_name_owner: false } })
  })
  for (const view of ['report', 'disposals']) {
    await page.goto(`/app/purchases?view=${view}`)
    await expect(page.getByRole('main')).toContainText(t('purchases.noAccess'))
    for (const key of ['purchases.report.pdf', 'purchases.report.csv', 'purchases.disposals.add']) {
      await expect(button(page, key)).toHaveCount(0)
    }
    await expect(page.getByRole('main').getByRole('combobox')).toHaveCount(0)
  }
})
