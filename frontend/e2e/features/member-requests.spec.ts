import { expect, test, type Page } from '@playwright/test'
import { day, has, hasText, locale, sessionFile, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { button, createChecklist, expectFitsOnPhone, loanList, loanSettings, look, pickEntry, showLoans, type LoanList } from './helpers.ts'
import { addMember, signInAs } from './members.ts'

test.skip(!has('modules/loans/RequestList.tsx'), 'members can not ask for loans')
// The members are signed in once for the whole file, and again after a test that failed.

type Entry = { uuid: string; name: string; identifier: string }
type Item = { uuid: string; quantity: number }

const id = Date.now()
const names = { viewer: `ask-viewer-${id}`, borrower: `ask-borrower-${id}`, editor: `ask-editor-${id}` }
const uuids: string[] = []
let admin: Page
let viewer: Page
let borrower: Page
let editor: Page
let made: Fixtures
let inventory: string
let chairs: Entry
let drill: Entry
let saw: Entry
let kit: number

const main = (page: Page) => page.getByRole('main')
const section = (page: Page, key: string) => main(page).locator('section section').filter({ has: page.getByRole('heading', { name: t(key), exact: true }) })
const own = (page: Page) => section(page, 'loans.requests.own')
const others = (page: Page) => section(page, 'loans.requests.title')
const reservations = (page: Page) => section(page, 'loans.reservations.title')
const form = (page: Page) => main(page).locator('form')
const dialog = (page: Page) => page.locator('[data-slot=dialog-content]').last()
const inDialog = (page: Page, key: string) => dialog(page).getByRole('button', { name: t(key), exact: true })
const switches = (changes: Record<string, boolean>) => call(admin, 'PATCH', `/api/loans/settings/${inventory}/`, changes)
const formatDay = (value: string) => new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeZone: 'UTC' }).format(new Date(value))
const formatDays = (from: string, to: string) => new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeZone: 'UTC' }).formatRange(new Date(from), new Date(to))
const ask = (items: Item[], from: number, to: number, more: object = {}) => call(viewer, 'POST', '/api/loans/requests/', {
  inventory, items: items.map(({ uuid, quantity }) => ({ entry: uuid, quantity })), kits: [], starts_on: day(from), ends_on: day(to), message: '', needs_everything: false, ...more,
})
const one = ({ uuid }: Entry): Item => ({ uuid, quantity: 1 })
const openLoans = async (page: Page) => (await call(page, 'GET', '/api/loans/')).filter((loan: { returned_at: string | null }) => !loan.returned_at)

/** Open the loans page with one of its lists. Older checkouts show all of them at once. */
async function openLoansPage(page: Page, list: LoanList = 'loans') {
  const lists = hasText('loans.lists.label')
  await page.goto(lists && list !== 'loans' ? `/app/loans?view=${list}` : '/app/loans')
  if (lists) await expect(loanList(page, 'loans')).toBeVisible()
  else await expect(main(page).getByRole('heading', { name: t('loans.history') })).toBeVisible()
  await expect(main(page).getByText(t('loans.loading'))).toHaveCount(0)
}

test.beforeAll(async ({ browser }) => {
  test.setTimeout(60_000)
  admin = await (await browser.newContext({ storageState: sessionFile })).newPage()
  await admin.goto('/app/dashboard')
  inventory = (await selectedInventory(admin)).uuid
  made = new Fixtures(admin, inventory)
  const room = await made.entry('Asking room', { type: 'area' })
  const create = async (name: string, quantity: number): Promise<Entry> => call(admin, 'GET', `/api/entries/${await made.entry(name, { parent: room, quantity })}/`)
  chairs = await create('Asking chairs', 5)
  drill = await create('Asking drill', 1)
  saw = await create('Asking saw', 1)
  kit = (await call(admin, 'POST', '/api/loans/kits/', { inventory, name: 'Asking kit', items: [{ entry: chairs.uuid, quantity: 2 }] })).id
  for (const role of ['viewer', 'borrower', 'editor'] as const) uuids.push(await addMember(admin, names[role], role))
  viewer = await signInAs(browser, names.viewer)
  borrower = await signInAs(browser, names.borrower)
  editor = await signInAs(browser, names.editor)
  // A new account starts in an inventory of its own.
  for (const page of [viewer, borrower, editor]) await page.evaluate((uuid) => localStorage.setItem('selectedInventoryUuid', uuid), inventory)
})

test.afterEach(async () => {
  // Every test starts without requests, reservations and loans.
  for (const loan of await openLoans(viewer)) await call(viewer, 'POST', `/api/loans/${loan.id}/return/`, { checklist: [], return_note: '' })
  for (const page of [viewer, editor]) {
    for (const found of await call(page, 'GET', `/api/loans/reservations/?inventory=${inventory}`)) {
      if (found.is_own) await call(page, 'POST', `/api/loans/reservations/${found.id}/cancel/`)
    }
  }
  for (const request of await call(viewer, 'GET', `/api/loans/requests/?inventory=${inventory}`)) await call(viewer, 'DELETE', `/api/loans/requests/${request.id}/`)
  await switches({ members_can_ask: true, only_admins_decide: false, only_editors_hand_out: false })
})

test.afterAll(async () => {
  await call(admin, 'DELETE', `/api/loans/kits/${kit}/`)
  for (const uuid of uuids) await call(admin, 'DELETE', `/api/inventories/${inventory}/members/${uuid}/`)
  await made.remove()
  for (const page of [admin, viewer, borrower, editor]) await page.context().close()
})

test('a Viewer asks for several things, and an Editor accepts a part of it', async () => {
  await openLoansPage(viewer)
  await expect(button(viewer, 'loans.mode.lend')).toHaveCount(0)
  await expect(button(viewer, 'loans.mode.reserve')).toHaveCount(0)
  await pickEntry(viewer, chairs.name)
  await expect(viewer.getByText(t('visitorRequests.needsEverything'), { exact: true })).toHaveCount(0)
  await pickEntry(viewer, drill.name)
  await expect(viewer.getByText(t('visitorRequests.needsEverything'), { exact: true })).toBeVisible()
  await form(viewer).locator('input[type=date]').nth(0).fill(day(3))
  await form(viewer).locator('input[type=date]').nth(1).fill(day(5))
  await form(viewer).locator('textarea').fill('For the summer party')
  await look(viewer, 'ask-form')
  await expectFitsOnPhone(viewer)
  await button(viewer, 'visitorRequests.send').click()
  await expect(own(viewer)).toContainText(t('loans.requests.state.open'))
  await expect(own(viewer)).toContainText('For the summer party')
  await expect(form(viewer).locator('textarea')).toHaveValue('')

  // Nobody else learns of it.
  await openLoansPage(borrower)
  await expect(others(borrower)).toHaveCount(0)
  await expect(button(borrower, 'loans.mode.lend')).toBeVisible()

  await openLoansPage(editor, 'requests')
  await expect(others(editor)).toContainText(names.viewer)
  await expect(others(editor)).toContainText('For the summer party')
  await expect(others(editor)).toContainText(formatDays(day(3), day(5)))
  await expect(others(editor).getByText(t('loans.requests.free'))).toHaveCount(2)
  await look(editor, 'ask-decide')
  await expectFitsOnPhone(editor)
  await others(editor).getByRole('button', { name: t('visitorRequests.accept'), exact: true }).click()
  await expect(inDialog(editor, 'loans.requests.acceptAndHandOut')).toHaveCount(0)
  await dialog(editor).getByRole('checkbox').nth(1).uncheck()
  await dialog(editor).locator('textarea').fill('The drill is broken')
  await look(editor, 'ask-accept')
  await expectFitsOnPhone(editor)
  await inDialog(editor, 'visitorRequests.accept').click()
  await expect(dialog(editor)).toHaveCount(0)
  await expect(others(editor).locator('details')).toContainText(t('loans.requests.answered_one', { count: 1 }))
  await showLoans(editor, 'reservations')
  await expect(reservations(editor)).toContainText(chairs.name)
  await expect(reservations(editor)).toContainText(names.viewer)

  await openLoansPage(viewer, 'own-requests')
  await expect(own(viewer)).toContainText(t('loans.requests.state.partly'))
  await expect(own(viewer)).toContainText('The drill is broken')
  await expect(own(viewer).getByRole('button', { name: t('loans.reservations.lend') })).toHaveCount(0)
  await look(viewer, 'ask-partly')
  await expectFitsOnPhone(viewer)
})

test('decline with an answer, withdraw, and take it off the list', async () => {
  await ask([one(drill)], 2, 4)
  await openLoansPage(editor, 'requests')
  await others(editor).getByRole('button', { name: t('visitorRequests.decline'), exact: true }).click()
  await dialog(editor).locator('textarea').fill('Next week would work')
  await inDialog(editor, 'visitorRequests.decline').click()
  await expect(dialog(editor)).toHaveCount(0)

  await openLoansPage(viewer, 'own-requests')
  await expect(own(viewer)).toContainText(t('loans.requests.state.declined'))
  await expect(own(viewer)).toContainText('Next week would work')
  await own(viewer).getByRole('button', { name: t('visitorRequests.forget'), exact: true }).click()
  await expect(own(viewer)).toHaveCount(0)

  await ask([one(saw)], 2, 4)
  await openLoansPage(viewer, 'own-requests')
  viewer.once('dialog', (question) => void question.accept())
  await own(viewer).getByRole('button', { name: t('visitorRequests.withdraw'), exact: true }).click()
  await expect(own(viewer)).toHaveCount(0)
  await openLoansPage(editor, 'requests')
  await expect(others(editor)).toHaveCount(0)
})

test('ask for the rest if something is taken', async () => {
  await call(editor, 'POST', '/api/loans/reservations/', { entry: drill.uuid, quantity: 1, starts_on: day(3), ends_on: day(3), notes: '' })
  await openLoansPage(viewer)
  for (const entry of [drill, saw]) await pickEntry(viewer, entry.name)
  await form(viewer).locator('input[type=date]').nth(0).fill(day(3))
  await form(viewer).locator('input[type=date]').nth(1).fill(day(5))
  await button(viewer, 'visitorRequests.send').click()
  await expect(dialog(viewer)).toContainText(t('loans.requests.askRest.rest', { items: saw.name }))
  await look(viewer, 'ask-rest')
  await expectFitsOnPhone(viewer)
  await inDialog(viewer, 'loans.requests.askRest.submit').click()
  await expect(own(viewer)).toContainText(saw.name)
  await expect(own(viewer)).not.toContainText(drill.name)
})

test('what is taken meanwhile can not be accepted', async () => {
  await ask([one(drill), one(saw)], 3, 5)
  await openLoansPage(editor, 'requests')
  await others(editor).getByRole('button', { name: t('visitorRequests.accept'), exact: true }).click()
  // Somebody is faster while the dialog is open.
  await call(editor, 'POST', '/api/loans/reservations/', { entry: drill.uuid, quantity: 1, starts_on: day(4), ends_on: day(4), notes: '' })
  await inDialog(editor, 'visitorRequests.accept').click()
  await expect(dialog(editor)).toContainText(t('loans.requests.missing.title'))
  await expect(dialog(editor)).toContainText(t('loans.requests.missing.rest', { items: saw.name }))
  await look(editor, 'ask-missing')
  await inDialog(editor, 'loans.requests.missing.acceptRest').click()
  await expect(dialog(editor)).toHaveCount(0)
  await openLoansPage(viewer, 'own-requests')
  await expect(own(viewer)).toContainText(t('loans.requests.state.partly'))
})

test('accept and hand out at once, with the checklist, and the Viewer gives it back', async () => {
  await admin.goto('/app/loans/checklists')
  await createChecklist(admin, 'lend', drill.name, 'Is the battery in it?')
  await ask([one(drill)], 0, 2)
  await openLoansPage(editor, 'requests')
  await others(editor).getByRole('button', { name: t('visitorRequests.accept'), exact: true }).click()
  await look(editor, 'ask-accept-hand-out')
  await expectFitsOnPhone(editor)
  await inDialog(editor, 'loans.requests.acceptAndHandOut').click()
  await expect(dialog(editor)).toContainText('Is the battery in it?')
  await dialog(editor).getByRole('checkbox').first().check()
  await dialog(editor).getByRole('button').last().click()
  await expect.poll(async () => (await openLoans(viewer)).length).toBe(1)
  expect(await openLoans(editor)).toHaveLength(0)

  await openLoansPage(viewer, 'own-requests')
  await expect(own(viewer)).toContainText(t('loans.requests.state.lent'))
  await showLoans(viewer, 'loans')
  await button(viewer, 'loans.markReturned').click()
  await expect.poll(async () => (await openLoans(viewer)).length).toBe(0)
  for (const { id: list } of await call(admin, 'GET', `/api/loans/checklists/?inventory=${inventory}`)) await call(admin, 'DELETE', `/api/loans/checklists/${list}/`)
})

test('the Viewer picks up what was accepted, or an Editor hands it out', async () => {
  const pickedUp = await ask([], 0, 2, { kits: [kit] })
  const handedOut = await ask([one(saw)], 0, 2)
  for (const request of [pickedUp, handedOut]) await call(editor, 'POST', `/api/loans/requests/${request.id}/accept/`, { answer: '' })
  await openLoansPage(viewer, 'own-requests')
  await own(viewer).getByRole('listitem').filter({ hasText: 'Asking kit' }).getByRole('button', { name: t('loans.reservations.lend'), exact: true }).click()
  await expect.poll(async () => (await openLoans(viewer)).length).toBe(1)

  await switches({ only_editors_hand_out: true })
  await openLoansPage(viewer, 'own-requests')
  await expect(own(viewer)).toContainText(t('loans.requests.editorHandsOut'))
  await expect(button(viewer, 'loans.reservations.lend')).toHaveCount(0)
  // Nor in the list of the reservations, if the Viewer has one.
  if (hasText('loans.lists.label') && await loanList(viewer, 'reservations').count() > 0) {
    await showLoans(viewer, 'reservations')
    await expect(button(viewer, 'loans.reservations.lend')).toHaveCount(0)
  }
  await openLoansPage(editor, 'reservations')
  await look(editor, 'ask-hand-out')
  await expectFitsOnPhone(editor)
  await reservations(editor).getByRole('button', { name: t('loans.requests.handOut', { name: names.viewer }), exact: true }).click()
  await expect.poll(async () => (await openLoans(viewer)).length).toBe(2)
  expect(await openLoans(editor)).toHaveLength(0)
})

test('the switches of the inventory', async () => {
  await admin.goto(loanSettings)
  const strict = admin.getByRole('switch', { name: t('loans.settings.onlyAdminsDecide') })
  await strict.click()
  await expect(strict).toBeChecked()
  await look(admin, 'ask-settings')
  await expectFitsOnPhone(admin)
  await ask([one(drill)], 1, 2)
  await openLoansPage(editor, 'requests')
  await expect(others(editor)).toHaveCount(0)
  await openLoansPage(admin, 'requests')
  await expect(others(admin)).toContainText(names.viewer)

  await admin.goto(loanSettings)
  await admin.getByRole('switch', { name: t('loans.settings.membersCanAsk') }).click()
  await expect(strict).toHaveCount(0)
  await openLoansPage(viewer, 'own-requests')
  await expect(own(viewer)).toContainText(drill.name)
  await expect(form(viewer)).toHaveCount(0)
  // It can still be answered.
  await openLoansPage(admin, 'requests')
  await expect(others(admin).getByRole('button', { name: t('visitorRequests.accept'), exact: true })).toBeEnabled()
})

test.describe('after a scan', () => {
  const sheet = (page: Page) => page.getByRole('group', { name: t('loans.title'), exact: true })
  const inSheet = (page: Page, key: string) => sheet(page).getByRole('button', { name: t(key), exact: true })
  const results = (page: Page) => page.getByRole('list', { name: t('scanActions.results') }).getByRole('listitem')

  async function scan(page: Page, entry: Entry) {
    await page.goto('/app/codemanagement')
    await button(page, 'manageCodes.useExternalBarcodeScanner').click()
    await expect(page.getByRole('textbox', { name: t('barcodeInput.label') })).toBeFocused()
    await page.keyboard.type(entry.identifier)
    await page.keyboard.press('Enter')
    await expect(sheet(page).getByRole('status')).not.toHaveText(t('loans.loading'))
  }

  test('ask, undo it, and ask again', async () => {
    await scan(viewer, chairs)
    await expect(inSheet(viewer, 'loans.scan.lend')).toHaveCount(0)
    for (const round of [1, 2]) {
      await inSheet(viewer, 'loans.requests.ask').click()
      await dialog(viewer).locator('input[name=quantity]').fill('2')
      await dialog(viewer).locator('input[name=starts]').fill(day(1))
      await dialog(viewer).locator('input[name=ends]').fill(day(3))
      if (round === 1) await look(viewer, 'ask-scan')
      await expectFitsOnPhone(viewer)
      await inDialog(viewer, 'visitorRequests.send').click()
      await expect(results(viewer).first()).toContainText(t('loans.scan.asked', { name: `${chairs.name} × 2`, days: formatDays(day(1), day(3)) }))
      if (round === 1) {
        await results(viewer).first().getByRole('button').first().click()
        await expect.poll(async () => (await call(viewer, 'GET', `/api/loans/requests/?inventory=${inventory}`)).length).toBe(0)
      }
      await scan(viewer, chairs)
    }
    await expect(sheet(viewer)).toContainText(t('loans.scan.youAsked', { days: formatDays(day(1), day(3)) }))
    await look(viewer, 'ask-scan-sheet')
    await expectFitsOnPhone(viewer)
    await scan(editor, chairs)
    await expect(sheet(editor)).toContainText(t('loans.scan.memberAsks', { name: names.viewer, days: formatDays(day(1), day(3)) }))
    await scan(borrower, chairs)
    await expect(sheet(borrower)).not.toContainText(names.viewer)
    await expect(inSheet(borrower, 'loans.requests.ask')).toHaveCount(0)
  })

  test('pick it up, or hand it out', async () => {
    for (const [page, key] of [[viewer, 'loans.scan.pickUp'], [editor, 'loans.scan.handOut']] as const) {
      const entry = page === viewer ? drill : saw
      const { id: request } = await ask([one(entry)], 0, 2)
      await call(editor, 'POST', `/api/loans/requests/${request}/accept/`, { answer: '' })
      await scan(page, entry)
      await inSheet(page, page === viewer ? 'loans.scan.pickUpTitle' : 'loans.scan.lend').click()
      if (page === viewer) await expect(dialog(page).locator('form')).toHaveCount(0)
      await look(page, `ask-scan-${page === viewer ? 'pick-up' : 'hand-out'}`)
      await expectFitsOnPhone(page)
      await dialog(page).getByRole('button', { name: t(key, { name: entry.name, date: formatDay(day(2)), member: names.viewer }), exact: true }).click()
      await expect(results(page).first()).toContainText(entry.name)
    }
    expect(await openLoans(viewer)).toHaveLength(2)
    expect(await openLoans(editor)).toHaveLength(0)
  })

  test('only pick up if asking is switched off', async () => {
    await switches({ members_can_ask: false })
    await scan(viewer, saw)
    await expect(sheet(viewer).getByRole('button')).toHaveCount(0)
  })
})

test('the calendar shows it only to the Viewer and to whoever decides', async () => {
  await ask([one(drill)], 0, 0, { kits: [kit] })
  for (const page of [viewer, editor]) {
    await page.goto('/app/loans/calendar')
    await expect(main(page).getByText(t('loans.calendar.status.requested'), { exact: true })).toHaveCount(2)
    await expect(main(page)).toContainText(drill.name)
    await expect(main(page)).toContainText(chairs.name)
    await look(page, `ask-calendar-${page === viewer ? 'viewer' : 'editor'}`)
    await expectFitsOnPhone(page)
  }
  const answer = borrower.waitForResponse(/\/api\/loans\/calendar\//)
  await borrower.goto('/app/loans/calendar')
  expect((await (await answer).json()).filter((item: { kind: string }) => item.kind === 'request')).toEqual([])
  await expect(main(borrower).getByText(t('loans.calendar.status.requested'), { exact: true })).toHaveCount(0)
})
