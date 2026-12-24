import { expect, test, type Page } from '@playwright/test'
import { day, has, locale, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { button, expectFitsOnPhone, look, picture } from './helpers.ts'

test.skip(!has('modules/loans/ScanActions.tsx'), 'no loans after a scan')

type Entry = { uuid: string; name: string; identifier: string }
type Loan = { id: number; quantity: number; due_at: string | null; notes: string; return_note: string; returned_at: string | null; photos: object[] }

let made: Fixtures
let area: Entry
let box: Entry
let chairs: Entry
let drill: Entry
let saw: Entry

test.beforeEach(async ({ page }) => {
  await page.goto('/app/dashboard')
  made = new Fixtures(page, (await selectedInventory(page)).uuid)
  const create = async (name: string, data: object): Promise<Entry> =>
    call(page, 'GET', `/api/entries/${await made.entry(name, data)}/`)
  area = await create('Lending cellar', { type: 'area' })
  box = await create('Lending box', { type: 'box', parent: area.uuid })
  chairs = await create('Lending chairs', { parent: area.uuid, quantity: 5 })
  drill = await create('Lending drill', { parent: area.uuid, quantity: 1 })
  saw = await create('Lending saw', { parent: area.uuid, quantity: 1 })
})
// Loans, reservations and checklists of an entry go with it.
test.afterEach(() => made.remove())

const formatDay = (value: string) => new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeZone: 'UTC' }).format(new Date(value))
const sheet = (page: Page) => page.locator('[data-slot=sheet-content]')
const group = (page: Page) => page.getByRole('group', { name: t('loans.title'), exact: true })
const lendButton = (page: Page) => group(page).getByRole('button', { name: t('loans.scan.lend'), exact: true })
const returnButton = (page: Page) => group(page).getByRole('button', { name: t('loans.scan.return'), exact: true })
/** The dialog on top. The sheet and the window of the external scanner are dialogs too. */
const dialog = (page: Page) => page.locator('[data-slot=dialog-content]').last()
const inDialog = (page: Page, key: string) => dialog(page).getByRole('button', { name: t(key), exact: true })
const results = (page: Page) => page.getByRole('list', { name: t('scanActions.results') }).getByRole('listitem')
const loansOf = async (page: Page, entry: Entry): Promise<Loan[]> =>
  (await call(page, 'GET', '/api/loans/')).filter((loan: { entry: string }) => loan.entry === entry.uuid)
const openLoans = async (page: Page, entry: Entry) => (await loansOf(page, entry)).filter((loan) => !loan.returned_at)
const lend = (page: Page, entry: Entry, data: object = {}) =>
  call(page, 'POST', '/api/loans/', { entry: entry.uuid, quantity: 1, due_at: null, notes: '', ...data })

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

test('lend some, undo it, and return with a note and a photo', async ({ page }) => {
  await openExternal(page)
  await type(page, chairs)
  await expect(group(page)).toContainText(t('loans.scan.status.free', { amount: 5 }))
  await expect(returnButton(page)).toBeDisabled()
  await look(page, 'scan-loans-sheet')
  await expectFitsOnPhone(page)
  await lendButton(page).click()
  await dialog(page).locator('input[name=quantity]').fill('2')
  await dialog(page).locator('input[name=due]').fill(day(3))
  await dialog(page).locator('input[name=notes]').fill('For the stage')
  await look(page, 'scan-loans-lend')
  await expectFitsOnPhone(page)
  await inDialog(page, 'loans.scan.lend').click()
  await expect(sheet(page)).toHaveCount(0)
  await expect(results(page).first()).toContainText(t('loans.scan.lentUntil', { name: `${chairs.name} × 2`, date: formatDay(day(3)) }))
  expect((await openLoans(page, chairs)).map(({ quantity, due_at, notes }) => [quantity, due_at?.slice(0, 10), notes])).toEqual([[2, day(3), 'For the stage']])

  await results(page).first().getByRole('button').click()
  await expect(results(page).first()).toContainText(t('scanActions.undone'))
  expect(await loansOf(page, chairs)).toEqual([])

  await lend(page, chairs, { quantity: 3 })
  await type(page, chairs)
  await expect(group(page)).toContainText(t('loans.scan.status.byYou'))
  await expect(group(page)).toContainText(t('loans.scan.status.free', { amount: 2 }))
  await returnButton(page).click()
  await expect(dialog(page)).toContainText(`${chairs.name} × 3`)
  await look(page, 'scan-loans-return')
  await expectFitsOnPhone(page)
  await inDialog(page, 'loans.returnNote.withNote').click()
  await dialog(page).getByRole('textbox').fill('One leg is loose')
  await dialog(page).locator('input[type=file]').setInputFiles(await picture(page, 'leg.jpg', 'gray'))
  await expect(dialog(page).getByRole('img')).toHaveCount(1)
  await dialog(page).locator('button[type=submit]').click()
  await expect(sheet(page)).toHaveCount(0)
  // Nothing brings a returned loan back.
  await expect(results(page).first()).toContainText(t('loans.scan.returned', { name: `${chairs.name} × 3` }))
  await expect(results(page).first().getByRole('button')).toHaveCount(0)
  const [loan] = await loansOf(page, chairs)
  expect([loan.return_note, loan.photos.length, loan.returned_at !== null]).toEqual(['One leg is loose', 1, true])
})

test('undo keeps a loan that is back already', async ({ page }) => {
  await openExternal(page)
  await type(page, drill)
  await lendButton(page).click()
  await inDialog(page, 'loans.scan.lend').click()
  await expect(results(page)).toHaveCount(1)
  const [loan] = await openLoans(page, drill)
  await call(page, 'POST', `/api/loans/${loan.id}/return/`, {})
  await results(page).first().getByRole('button').click()
  await expect(results(page).first()).toContainText(t('loans.scan.returnedMeanwhile'))
  expect(await loansOf(page, drill)).toHaveLength(1)
})

test('lend and return a series, and refuse what is not free', async ({ page }) => {
  await openExternal(page)
  await page.getByRole('switch').click()
  await type(page, drill)
  await lendButton(page).click()
  await dialog(page).locator('input[name=due]').fill(day(2))
  await dialog(page).locator('input[name=notes]').fill('Summer party')
  await expect(dialog(page)).toContainText(t('loans.scan.seriesHint'))
  await inDialog(page, 'loans.scan.lend').click()
  await expect(page.getByText(t('loans.scan.kept.lendUntil', { date: formatDay(day(2)) }))).toBeVisible()
  // Faster than the server answers. The trigger pulled twice doesn't lend the only saw twice.
  await type(page, chairs, saw, saw, box)
  await expect(results(page)).toHaveCount(5)
  await expect(results(page).nth(1)).toHaveAttribute('data-result', 'failed')
  await expect(results(page).nth(1)).toContainText(t('loans.errors.codes.entry_not_available'))
  await look(page, 'scan-loans-series')
  await expectFitsOnPhone(page)
  for (const entry of [drill, chairs, saw, box]) {
    expect((await openLoans(page, entry)).map(({ quantity, due_at, notes }) => [quantity, due_at?.slice(0, 10), notes])).toEqual([[1, day(2), 'Summer party']])
  }
  // An area can't be lent out, so the sheet asks, without these buttons.
  await type(page, area)
  await expect(sheet(page)).toContainText(area.name)
  await expect(group(page)).toHaveCount(0)
  await page.keyboard.press('Escape')

  await page.getByRole('switch').click()
  await page.getByRole('switch').click()
  await type(page, drill)
  await returnButton(page).click()
  await inDialog(page, 'loans.scan.return').click()
  await expect(page.getByText(t('loans.scan.kept.return'))).toBeVisible()
  await type(page, saw, box, saw)
  await expect(results(page)).toHaveCount(9)
  await expect(results(page).first()).toContainText(t('loans.scan.nothingToReturn'))
  expect([await openLoans(page, saw), await openLoans(page, box)]).toEqual([[], []])

  // Two loans of the same article: the series asks which one.
  await lend(page, chairs, { quantity: 2, notes: 'Garden' })
  await type(page, chairs)
  await dialog(page).getByRole('listitem').filter({ hasText: 'Garden' }).getByRole('button', { name: t('loans.scan.return'), exact: true }).click()
  await expect(results(page)).toHaveCount(10)
  expect((await openLoans(page, chairs)).map(({ notes }) => notes)).toEqual(['Summer party'])
})

test('pick up a reservation, also in a series', async ({ page }) => {
  const reserve = (entry: Entry, from: number, to: number) => call(page, 'POST', '/api/loans/reservations/', {
    entry: entry.uuid, quantity: 1, starts_on: day(from), ends_on: day(to), notes: '',
  })
  await reserve(drill, 0, 2)
  await reserve(chairs, 0, 1)
  await reserve(saw, 4, 5)
  const pickUp = (entry: Entry, last: number) =>
    dialog(page).getByRole('button', { name: t('loans.scan.pickUp', { name: entry.name, date: formatDay(day(last)) }), exact: true })
  await openExternal(page)
  await type(page, drill)
  await expect(group(page)).toContainText(t('loans.scan.status.notFree'))
  await lendButton(page).click()
  // It takes the only drill, so there is nothing else to lend.
  await expect(dialog(page).locator('form')).toHaveCount(0)
  await expectFitsOnPhone(page)
  await pickUp(drill, 2).click()
  await expect(results(page)).toHaveCount(1)
  await expect(results(page).first().getByRole('button')).toHaveCount(0)
  expect((await openLoans(page, drill)).map(({ due_at }) => due_at?.slice(0, 10))).toEqual([day(2)])

  await page.getByRole('switch').click()
  await type(page, saw)
  await lendButton(page).click()
  await expect(dialog(page)).toContainText(t('loans.scan.reservedFrom', { date: formatDay(day(4)) }))
  // Without a due date it would still be out on that day.
  await inDialog(page, 'loans.scan.lend').click()
  await expect(dialog(page).getByRole('alert')).toHaveText(t('loans.errors.codes.entry_reserved', { date: formatDay(day(4)) }))
  await dialog(page).locator('input[name=due]').fill(day(1))
  await inDialog(page, 'loans.scan.lend').click()
  await expect(results(page)).toHaveCount(2)
  await type(page, chairs)
  await expect(dialog(page).locator('input[name=due]')).toHaveValue(day(1))
  // A change here is only for this one.
  await expect(dialog(page)).not.toContainText(t('loans.scan.seriesHint'))
  await look(page, 'scan-loans-reservation')
  await pickUp(chairs, 1).click()
  await expect(results(page)).toHaveCount(3)
  // Closing the question lends nothing and goes on.
  await reserve(box, 0, 0)
  await type(page, box)
  await inDialog(page, 'actions.cancel').click()
  await type(page, chairs)
  await expect(results(page)).toHaveCount(4)
  expect([(await openLoans(page, box)).length, (await openLoans(page, chairs)).length]).toEqual([0, 2])
})

test('checklists are asked, also in a series', async ({ page }) => {
  const settings = `/api/loans/settings/${made.inventory}/`
  const before = await call(page, 'GET', settings)
  await call(page, 'PATCH', settings, { lending_checklists: true, return_checklists: true })
  try {
    const item = (text: string, required: boolean, blocks_lending = false) => ({ text, required, blocks_lending })
    await call(page, 'POST', '/api/loans/checklists/', { kind: 'lend', entry: saw.uuid, add_general: false, items: [item('Blade is covered', false)] })
    await call(page, 'POST', '/api/loans/checklists/', { kind: 'return', entry: saw.uuid, add_general: false, items: [item('Blade is sharp', true, true)] })
    await openExternal(page)
    await page.getByRole('switch').click()
    await type(page, drill)
    await lendButton(page).click()
    await inDialog(page, 'loans.scan.lend').click()
    await expect(results(page)).toHaveCount(1)
    await type(page, saw)
    await expect(dialog(page)).toContainText('Blade is covered')
    await expectFitsOnPhone(page)
    // Another code goes nowhere while something is asked. Its Enter must not answer the question.
    await page.keyboard.type(chairs.identifier)
    await page.keyboard.press('Enter')
    await expect(dialog(page)).toContainText('Blade is covered')
    expect(await openLoans(page, saw)).toEqual([])
    await dialog(page).getByRole('checkbox').check()
    await dialog(page).locator('button[type=submit]').click()
    await expect(results(page)).toHaveCount(2)

    await page.getByRole('switch').click()
    await type(page, saw)
    await returnButton(page).click()
    await inDialog(page, 'loans.scan.return').click()
    await dialog(page).getByRole('button', { name: t('loans.checklists.states.return.problem'), exact: true }).click()
    await dialog(page).getByRole('textbox').fill('Teeth are missing')
    await dialog(page).locator('button[type=submit]').click()
    await expect(results(page)).toHaveCount(3)
    // The problem holds it.
    await type(page, saw)
    await expect(group(page)).toContainText(t('loans.scan.status.notFree'))
    await expect(lendButton(page)).toBeDisabled()
  } finally {
    await call(page, 'PATCH', settings, { lending_checklists: before.lending_checklists, return_checklists: before.return_checklists })
  }
})

test('on the page that the camera of the phone opened', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const inventory = (await call(page, 'GET', '/api/inventories/')).find(({ uuid }: { uuid: string }) => uuid === made.inventory)
  await page.goto(`/i/${inventory.identifier}/${box.identifier}`)
  const bar = page.getByRole('region', { name: t('scanActions.scanned') })
  await bar.getByRole('button', { name: t('loans.scan.lend'), exact: true }).click()
  // A box is one piece.
  await expect(dialog(page).locator('input[name=quantity]')).toHaveCount(0)
  await inDialog(page, 'loans.scan.lend').click()
  await expect(results(page).first()).toContainText(t('loans.scan.lent', { name: box.name }))
  await expect(group(page)).toContainText(t('loans.scan.status.byYou'))
  await expect(lendButton(page)).toBeDisabled()
  await look(page, 'scan-loans-bar')
  await expectFitsOnPhone(page)
  // The buttons follow when it is undone.
  await results(page).first().getByRole('button').click()
  await expect(group(page)).toContainText(t('loans.scan.status.free', { amount: 1 }))
  await expect(returnButton(page)).toBeDisabled()
  await lendButton(page).click()
  await inDialog(page, 'loans.scan.lend').click()
  await returnButton(page).click()
  await inDialog(page, 'loans.scan.return').click()
  await expect(results(page)).toHaveCount(3)
  expect(await openLoans(page, box)).toEqual([])
})

test('without the module, nothing of it shows', async ({ page }) => {
  await page.route('**/api/modules/', async (route) => {
    const response = await route.fetch()
    const { modules, uses, ...rest } = await response.json()
    delete uses.loans
    await route.fulfill({ response, json: { ...rest, uses, modules: modules.filter((name: string) => name !== 'loans') } })
  })
  let asked = 0
  page.on('request', (request) => { if (request.url().includes('/api/loans/entries/')) asked += 1 })
  await openExternal(page)
  await type(page, drill)
  await expect(sheet(page).getByRole('button', { name: t('scanActions.take'), exact: true })).toBeEnabled()
  await expect(group(page)).toHaveCount(0)
  expect(asked).toBe(0)
})
