import { expect, test, type Page } from '@playwright/test'
import { day, has, sessionFile, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { button, collectionSettings, expectFitsOnPhone, loanSettings, look, showLoans } from './helpers.ts'
import { addMember, signInAs, type Role } from './members.ts'

test.skip(!has('src/hooks/use-can.ts'), 'no roles for members')
// One sign-in per role for the whole file.
test.describe.configure({ mode: 'serial' })

const id = Date.now()
const names = { viewer: `m-viewer-${id}`, borrower: `m-borrower-${id}`, editor: `m-editor-${id}` }
const uuids: Partial<Record<Role, string>> = {}
let admin: Page
let viewer: Page
let borrower: Page
let editor: Page
let made: Fixtures
let inventory: string
let tent: string
let stove: string
let room: string
let kit: number
let collection: string

const main = (page: Page) => page.getByRole('main')
const card = (page: Page, name: string) => page.locator(`section[aria-labelledby^=${name}-]`)
const switches = (changes: Record<string, boolean>) => call(admin, 'PATCH', `/api/inventories/${inventory}/role-settings/`, changes)
const setting = (module: string, values: object) => call(admin, 'PATCH', `/api/modules/${module}/settings/${inventory}/`, values)
const lend = (page: Page, entry: string) => call(page, 'POST', '/api/loans/', { entry, quantity: 1, checklist: [] })

test.beforeAll(async ({ browser }) => {
  test.setTimeout(60_000)
  admin = await (await browser.newContext({ storageState: sessionFile })).newPage()
  await admin.goto('/app/dashboard')
  inventory = (await selectedInventory(admin)).uuid
  made = new Fixtures(admin, inventory)
  room = await made.entry('Module room', { type: 'area' })
  tent = await made.entry('Module tent', { parent: room, quantity: 9 })
  stove = await made.entry('Module stove', { parent: room, quantity: 9 })
  kit = (await call(admin, 'POST', '/api/loans/kits/', { inventory, name: 'Module kit', items: [{ entry: stove, quantity: 1 }] })).id
  for (const role of ['viewer', 'borrower', 'editor'] as const) uuids[role] = await addMember(admin, names[role], role)
  viewer = await signInAs(browser, names.viewer)
  borrower = await signInAs(browser, names.borrower)
  editor = await signInAs(browser, names.editor)
  collection = (await call(editor, 'POST', '/api/collections/', { inventory, name: 'Module trips', description: '' })).uuid
  await call(editor, 'POST', `/api/collections/${collection}/entries/`, { entries: [tent] })
})

test.afterAll(async () => {
  await switches({ only_admins_publish: false })
  await setting('stocktake', { only_admins_start: null })
  await call(admin, 'PATCH', `/api/loans/settings/${inventory}/`, { only_own_returns: false, show_names: false, members_can_ask: true })
  for (const { uuid } of await call(admin, 'GET', `/api/stocktake/stocktakes/?inventory=${inventory}`)) await call(admin, 'DELETE', `/api/stocktake/stocktakes/${uuid}/`)
  await call(editor, 'DELETE', `/api/collections/${collection}/`)
  await call(admin, 'DELETE', `/api/loans/kits/${kit}/`)
  for (const uuid of Object.values(uuids)) await call(admin, 'DELETE', `/api/inventories/${inventory}/members/${uuid}/`)
  await made.remove()
  for (const page of [admin, viewer, borrower, editor]) await page.context().close()
})

test('a Viewer reads the pages of the modules', async () => {
  // Otherwise there is a form to ask for things, see member-requests.spec.ts.
  await call(admin, 'PATCH', `/api/loans/settings/${inventory}/`, { members_can_ask: false })
  await call(admin, 'PUT', `/api/sales/entries/${tent}/`, { price: null, note: '', stock_mode: 'keep', stock_number: 0, only_in_kits: false })
  await viewer.goto(`/app/articles/${tent}`)
  await expect(card(viewer, 'collections')).toContainText('Module trips')
  await expect(card(viewer, 'sales')).toBeVisible()
  await expect(main(viewer).locator('form, input, select, textarea')).toHaveCount(0)
  await expect(main(viewer).getByRole('switch')).toHaveCount(0)
  await expect(card(viewer, 'publicpage')).toHaveCount(0)
  await expectFitsOnPhone(viewer)
  await look(viewer, 'viewer-article-modules')
  await call(admin, 'DELETE', `/api/sales/entries/${tent}/`)

  for (const [path, heading] of [
    ['loans', t('loans.history')], ['loans/kits', 'Module kit'], ['collections', t('modules.collections.name')],
    [`collections/${collection}`, 'Module trips'], ['sales', t('sales.offers')], ['stocktake', t('modules.stocktake.name')],
  ]) {
    await viewer.goto(`/app/${path}`)
    await expect(main(viewer).getByRole('heading', { name: heading }).first(), path).toBeVisible()
    // Nothing is still loading, so what is not there now does not come.
    await viewer.waitForLoadState('networkidle')
    await expect(main(viewer).locator('form, select, textarea, input:not([type=search])'), path).toHaveCount(0)
    await expect(main(viewer).getByRole('switch'), path).toHaveCount(0)
    await expectFitsOnPhone(viewer)
  }
  await viewer.goto('/app/loans/kits')
  await expect(main(viewer).getByText('Module kit')).toBeVisible()
  for (const key of ['lend', 'new', 'edit']) await expect(button(viewer, `loans.kits.${key}`)).toHaveCount(0)
  await viewer.goto('/app/loans/checklists')
  await expect(main(viewer)).toContainText(t('roles.pageRefused'))
})

test('the purchases say who sets them up', async () => {
  await editor.goto('/app/purchases')
  if ((await call(admin, 'GET', `/api/purchases/inventories/${inventory}/`)).set_up) return
  await expect(main(editor)).toContainText(t('purchases.setUp.byAdmin'))
  await editor.goto('/app/inventory-settings/purchases')
  await expect(main(editor)).toContainText(t('purchases.setUp.byAdmin'))
})

test('a Borrower lends and reserves for themselves', async () => {
  await borrower.goto('/app/loans/kits')
  // Other tests may have left kits of their own. The page is a section too, so take the innermost one.
  const own = main(borrower).locator('section').filter({ has: borrower.getByRole('heading', { name: 'Module kit', exact: true }) }).last()
  await expect(own.getByRole('button', { name: t('loans.kits.lend'), exact: true })).toBeVisible()
  await expect(button(borrower, 'loans.kits.new')).toHaveCount(0)
  await expect(button(borrower, 'loans.kits.edit')).toHaveCount(0)

  await call(borrower, 'POST', '/api/loans/reservations/', { entry: tent, quantity: 1, starts_on: day(0), ends_on: day(1), notes: '' })
  await borrower.goto('/app/loans')
  await expect(button(borrower, 'loans.create')).toBeVisible()
  await expect(main(borrower).getByRole('link', { name: t('loans.checklists.title') })).toHaveCount(0)
  await expect(borrower.locator('#loans-show-names')).toHaveCount(0)
  await expectFitsOnPhone(borrower)

  // The Editor can cancel it, but not pick it up in another name.
  await editor.goto('/app/loans')
  await showLoans(editor, 'reservations')
  await expect(button(editor, 'loans.reservations.cancel')).toBeVisible()
  await expect(button(editor, 'loans.reservations.lend')).toHaveCount(0)
  await showLoans(borrower, 'reservations')
  await button(borrower, 'loans.reservations.lend').click()
  await showLoans(borrower, 'loans')
  await expect(button(borrower, 'loans.markReturned')).toBeVisible()
  await button(borrower, 'loans.markReturned').click()
  await expect(button(borrower, 'loans.markReturned')).toHaveCount(0)
})

test('an Editor gives back for others, unless the inventory leaves it to them', async () => {
  const scan = async (page: Page) => {
    const { identifier } = await call(admin, 'GET', `/api/entries/${stove}/`)
    await page.goto('/app/codemanagement')
    await button(page, 'manageCodes.useExternalBarcodeScanner').click()
    await expect(page.getByRole('textbox', { name: t('barcodeInput.label') })).toBeFocused()
    await page.keyboard.type(identifier)
    await page.keyboard.press('Enter')
    const sheet = page.locator('[data-slot=sheet-content]')
    await expect(sheet.getByRole('status').filter({ hasText: /·/ })).toBeVisible()
    return sheet
  }
  const lendButton = { name: t('loans.scan.lend'), exact: true }
  const returnButton = { name: t('loans.scan.return'), exact: true }
  await lend(borrower, stove)
  await call(admin, 'PATCH', `/api/loans/settings/${inventory}/`, { show_names: true })

  const seen = await scan(viewer)
  await expect(seen.getByRole('button', lendButton)).toHaveCount(0)
  await expect(seen.getByRole('button', returnButton)).toHaveCount(0)

  await admin.goto(loanSettings)
  await admin.getByRole('switch', { name: t('loans.settings.onlyOwnReturns') }).click()
  await expect(admin.getByRole('switch', { name: t('loans.settings.onlyOwnReturns') })).toBeChecked()
  await expect((await scan(editor)).getByRole('button', returnButton)).toBeDisabled()
  await admin.getByRole('switch', { name: t('loans.settings.onlyOwnReturns') }).click()
  await expect(admin.getByRole('switch', { name: t('loans.settings.onlyOwnReturns') })).not.toBeChecked()

  const sheet = await scan(editor)
  await sheet.getByRole('button', returnButton).click()
  const dialog = editor.getByRole('dialog').filter({ hasText: t('loans.scan.noUndo') })
  // Whose it is, because it can be of several people.
  await expect(dialog).toContainText(t('loans.scan.status.byName', { name: names.borrower }))
  await look(editor, 'editor-return-dialog')
  await dialog.getByRole('button', returnButton).click()
  await expect.poll(async () => (await call(borrower, 'GET', '/api/loans/')).filter((loan: { returned_at: string | null }) => !loan.returned_at).length).toBe(0)
  const told = await call(borrower, 'GET', '/api/notifications/')
  expect(JSON.stringify(told)).toContain('loan_returned')
})

test('with the switch, only Admins start and finish a stocktake', async () => {
  await editor.goto('/app/stocktake')
  await expect(button(editor, 'stocktake.start.button')).toBeVisible()
  const { uuid } = await call(editor, 'POST', '/api/stocktake/stocktakes/', { inventory, place: room })
  await editor.goto(`/app/stocktake/${uuid}`)
  await expect(button(editor, 'stocktake.finish.open')).toBeVisible()
  await expect(button(editor, 'stocktake.delete')).toHaveCount(0)

  await setting('stocktake', { only_admins_start: true })
  await editor.goto(`/app/stocktake/${uuid}`)
  await button(editor, 'stocktake.tick', { name: 'Module tent' }).click()
  await expect(editor.locator('[data-progress]')).toHaveAttribute('data-progress', '1/2')
  await expect(button(editor, 'stocktake.finish.open')).toHaveCount(0)
  await editor.goto('/app/stocktake')
  await expect(main(editor).getByRole('link', { name: /1/ }).first()).toBeVisible()
  await editor.waitForLoadState('networkidle')
  await expect(button(editor, 'stocktake.start.button')).toHaveCount(0)

  await viewer.goto(`/app/stocktake/${uuid}`)
  await expect(viewer.locator('[data-progress]')).toBeVisible()
  await expect(button(viewer, 'stocktake.tick', { name: 'Module stove' })).toHaveCount(0)
  await expect(button(viewer, 'stocktake.rename')).toHaveCount(0)
  await expect(button(viewer, 'stocktake.download')).toBeVisible()
  await expectFitsOnPhone(viewer)
  await look(viewer, 'viewer-stocktake')
})

test('with the switch, an Editor closes public pages but opens none', async () => {
  const url = collectionSettings(`/app/collections/${collection}`)
  const toggle = editor.getByRole('switch', { name: t('collections.public.enable') })
  await editor.goto(url)
  await toggle.click()
  await button(editor, 'collections.public.confirm').click()
  await expect(toggle).toBeChecked()
  await call(editor, 'PUT', `/api/publicpage/entries/${tent}/`, { show_name: true, show_photo: false, allow_contact: false, note: 'Back to the shelf' })

  await switches({ only_admins_publish: true })
  await editor.goto(`/app/articles/${tent}`)
  const page = card(editor, 'publicpage')
  // What is on can be switched off. What is off can't be switched on.
  await expect(page.getByRole('checkbox', { name: t('publicpage.card.showName') })).toBeChecked()
  await expect(page.getByText(t('publicpage.card.allowContact'))).toHaveCount(0)
  await expect(page.getByRole('textbox')).toHaveCount(0)
  await page.getByRole('switch').click()
  await expect(page).toHaveCount(0)

  await editor.goto(url)
  await expect(toggle).toBeChecked()
  await expectFitsOnPhone(editor)
  await look(editor, 'editor-collection-closing')
  await toggle.click()
  await expect(toggle).toHaveCount(0)
  await switches({ only_admins_publish: false })
  await editor.goto(url)
  await expect(toggle).not.toBeChecked()
})
