import { expect, test, type Page } from '@playwright/test'
import { has, hasText, sessionFile, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { button, entryActions, expectFitsOnBoth, expectFitsOnPhone, look, openEntryActions } from './helpers.ts'
import { addMember, signInAs, type Role } from './members.ts'

test.skip(!has('src/hooks/use-can.ts'), 'no roles for members')
// One sign-in per role for the whole file.
test.describe.configure({ mode: 'serial' })

const id = Date.now()
const names = { viewer: `viewer-${id}`, borrower: `borrower-${id}`, editor: `editor-${id}` }
const uuids: Partial<Record<Role, string>> = {}
let admin: Page
let viewer: Page
let borrower: Page
let editor: Page
let made: Fixtures
let inventory: { uuid: string; name: string }
let area: string
let shelf: string
let box: string
let article: string

test.beforeAll(async ({ browser }) => {
  test.setTimeout(60_000)
  admin = await (await browser.newContext({ storageState: sessionFile })).newPage()
  await admin.goto('/app/dashboard')
  inventory = await selectedInventory(admin)
  made = new Fixtures(admin, inventory.uuid)
  area = await made.entry('Role room', { type: 'area' })
  shelf = await made.entry('Role shelf', { type: 'shelf', parent: area })
  box = await made.entry('Role box', { type: 'box', parent: area })
  article = await made.entry('Role lamp', { parent: area, quantity: 7, description: 'Warm light', manufacturer: 'Lumen Ltd' })
  await made.entry('Role bulb', { parent: shelf, quantity: 2 })
  for (const role of ['viewer', 'borrower', 'editor'] as const) uuids[role] = await addMember(admin, names[role], role)
  viewer = await signInAs(browser, names.viewer)
  borrower = await signInAs(browser, names.borrower)
  editor = await signInAs(browser, names.editor)
})

test.afterAll(async () => {
  await switches({ editors_delete: false, borrowers_take_stock: false, everybody_sees_history: false, only_admins_publish: false })
  for (const uuid of Object.values(uuids)) await call(admin, 'DELETE', `/api/inventories/${inventory.uuid}/members/${uuid}/`)
  await made.remove()
  for (const page of [admin, viewer, borrower, editor]) await page.context().close()
})

const row = (page: Page, name: string) => main(page).getByRole('row').filter({ hasText: name })
const switches = (changes: Record<string, boolean>) => call(admin, 'PATCH', `/api/inventories/${inventory.uuid}/role-settings/`, changes)
const setRole = (member: Role, role: Role) => call(admin, 'PATCH', `/api/inventories/${inventory.uuid}/members/${uuids[member]}/`, { role })
const main = (page: Page) => page.getByRole('main')
const sheet = (page: Page) => page.locator('[data-slot=sheet-content]')
const createButton = (page: Page) => page.locator('[data-floating-create-button]')
const menus = (page: Page) => main(page).getByRole('button', { name: new RegExp(`^${t('actions.actionsFor', { label: '' }).trim()}`) })
const historyCard = (page: Page) => main(page).getByRole('button', { name: new RegExp(`^${t('history.title')}`) })

async function scan(page: Page, entry: string) {
  const { identifier } = await call(admin, 'GET', `/api/entries/${entry}/`)
  await page.goto('/app/codemanagement')
  await button(page, 'manageCodes.useExternalBarcodeScanner').click()
  await expect(page.getByRole('textbox', { name: t('barcodeInput.label') })).toBeFocused()
  await page.keyboard.type(identifier)
  await page.keyboard.press('Enter')
  await expect(sheet(page)).toContainText('Role lamp')
  await expect(sheet(page).getByRole('button', { name: t('scanActions.open') })).toBeEnabled()
}

test('a Viewer reads an article without a form', async () => {
  await viewer.goto(`/app/articles/${article}`)
  await expect(main(viewer).getByRole('heading', { name: 'Role lamp', level: 1 })).toBeVisible()
  for (const text of [/^7$/, 'Warm light', 'Role room', 'Lumen Ltd']) await expect(main(viewer).getByRole('definition').filter({ hasText: text })).toBeVisible()
  await expect(main(viewer).locator('form, input, select, textarea')).toHaveCount(0)
  await expect(entryActions(viewer)).toHaveCount(0)
  await expect(button(viewer, 'articles.page.saveChanges')).toHaveCount(0)
  await expect(historyCard(viewer)).toHaveCount(0)
  await expectFitsOnBoth(viewer)
  await look(viewer, 'viewer-article')
})

test('a Viewer sees places without buttons to change them', async () => {
  await viewer.goto('/app/dashboard')
  await expect(main(viewer).getByRole('heading', { name: t('dashboard.overview') })).toBeVisible()
  await expect(main(viewer).getByRole('heading', { name: t('dashboard.quickActions') })).toHaveCount(0)
  await expect(button(viewer, 'dashboard.viewCategories')).toHaveCount(0)

  await viewer.goto('/app/areas')
  await expect(main(viewer).getByRole('heading', { name: 'Role room' })).toBeVisible()
  await expect(button(viewer, 'areas.newArea')).toHaveCount(0)
  await expect(menus(viewer)).toHaveCount(0)

  for (const [path, name] of [[`areas/${area}`, 'Role room'], [`shelves/${shelf}`, 'Role shelf'], [`boxes/${box}`, 'Role box']]) {
    await viewer.goto(`/app/${path}`)
    await expect(main(viewer).getByRole('heading', { name, level: 1 })).toBeVisible()
    // The first one is only there once areas can be inside areas.
    for (const key of ['areas.detail.actions.area', 'areas.detail.actions.shelf', 'areas.detail.actions.box', 'shelves.edit', 'boxes.editBox', 'navActions.editIdentifier', 'areas.detail.addArticleToShelf', 'areas.detail.renameShelf', 'areas.detail.deleteShelf'].filter(hasText)) {
      await expect(button(viewer, key), `${key} on ${path}`).toHaveCount(0)
    }
    // With the export, everybody can select. bulk-search.spec.ts checks that a Viewer gets no other action.
    if (!has('src/components/bulk/ExportDialog.tsx')) await expect(button(viewer, 'inventory.selection.start')).toHaveCount(0)
    await expect(createButton(viewer)).toHaveCount(0)
    await expect(menus(viewer)).toHaveCount(0)
    await expect(historyCard(viewer)).toHaveCount(0)
    await expect(main(viewer).locator('input[type=file]')).toHaveCount(0)
    await expect(entryActions(viewer)).toHaveCount(0)
    await expectFitsOnPhone(viewer)
  }
})

test('pages for others say that the role does not allow them', async () => {
  for (const path of ['articles/new', 'magic-article-import', 'barcode-article-import', 'manage-categories-and-fields']) {
    await viewer.goto(`/app/${path}`)
    await expect(main(viewer), path).toContainText(t('roles.pageRefused'))
  }
  await editor.goto('/app/manage-categories-and-fields')
  await expect(main(editor)).toContainText(t('roles.pageRefused'))
})

test('everybody can scan, but only Editors print codes', async () => {
  await scan(viewer, article)
  for (const key of ['scanActions.take', 'scanActions.add', 'scanActions.move', 'articles.pieces.back']) {
    await expect(sheet(viewer).getByRole('button', { name: t(key), exact: true }), key).toHaveCount(0)
  }
  await expectFitsOnPhone(viewer)
  await look(viewer, 'viewer-scan')
  await sheet(viewer).getByRole('button', { name: t('scanActions.open') }).click()
  await expect(viewer).toHaveURL(new RegExp(`/app/articles/${article}`))

  await viewer.goto('/app/codemanagement')
  await expect(main(viewer).getByRole('heading', { name: t('manageCodes.scan'), level: 1 })).toBeVisible()
  await expect(main(viewer).getByRole('heading', { name: t('manageCodes.options') })).toHaveCount(0)
  await editor.goto('/app/codemanagement')
  await expect(main(editor).getByRole('heading', { name: t('manageCodes.options') })).toBeVisible()
})

test('a Borrower takes pieces only with the switch, and gives back what was too much', async () => {
  await scan(borrower, article)
  await expect(sheet(borrower).getByRole('button', { name: t('scanActions.take'), exact: true })).toHaveCount(0)
  await switches({ borrowers_take_stock: true })
  await scan(borrower, article)
  await expect(sheet(borrower).getByRole('button', { name: t('scanActions.add'), exact: true })).toHaveCount(0)
  await expect(sheet(borrower).getByRole('button', { name: t('scanActions.move'), exact: true })).toHaveCount(0)
  await expectFitsOnPhone(borrower)
  await look(borrower, 'borrower-scan')
  await sheet(borrower).getByRole('button', { name: t('scanActions.take'), exact: true }).click()
  const result = borrower.getByRole('list', { name: t('scanActions.results') }).getByRole('listitem').first()
  await expect(result).toContainText(t('scanActions.taken', { amount: 1, name: 'Role lamp', quantity: 6 }))
  await result.getByRole('button').click()
  await expect(result).toContainText(t('scanActions.undone'))
  expect((await call(admin, 'GET', `/api/entries/${article}/`)).quantity).toBe(7)
  await switches({ borrowers_take_stock: false })
})

test('an Editor changes entries, and deletes them only with the switch', async () => {
  await editor.goto(`/app/articles/${article}`)
  await expect(editor.locator('input[name=quantity]')).toHaveValue('7')
  await expect(historyCard(editor)).toBeVisible()
  const actions = await openEntryActions(editor)
  await expect(actions.getByRole('button', { name: t('articles.page.duplicate'), exact: true })).toBeVisible()
  await expect(actions.getByRole('button', { name: t('navActions.delete'), exact: true })).toHaveCount(0)
  await editor.goto('/app/areas')
  await expect(button(editor, 'areas.newArea')).toBeVisible()
  const menu = main(editor).getByRole('button', { name: t('actions.actionsFor', { label: 'Role room' }), exact: true })
  await menu.click()
  await expect(main(editor).getByRole('button', { name: t('actions.rename'), exact: true })).toBeVisible()
  await expect(main(editor).getByRole('button', { name: t('actions.delete'), exact: true })).toHaveCount(0)

  await switches({ editors_delete: true })
  await editor.goto('/app/areas')
  await menu.click()
  await expect(main(editor).getByRole('button', { name: t('actions.delete'), exact: true })).toBeVisible()
  await editor.goto(`/app/articles/${article}`)
  await openEntryActions(editor)
  await expect(actions.getByRole('button', { name: t('navActions.delete'), exact: true })).toBeVisible()
  await switches({ editors_delete: false })
})

test('everybody sees the history with the switch', async () => {
  await switches({ everybody_sees_history: true })
  await viewer.goto(`/app/articles/${article}`)
  await expect(historyCard(viewer)).toContainText(t('history.createdBy', { name: '', date: '' }).split(' ')[0])
  await switches({ everybody_sees_history: false })
})

test('the page follows when the role goes down while it is open', async () => {
  await editor.goto(`/app/articles/${article}`)
  await editor.locator('input[name=quantity]').fill('99')
  await setRole('editor', 'viewer')
  await button(editor, 'articles.page.saveChanges').click()
  await expect(main(editor).getByRole('alert')).toContainText(t('apiErrors.roleInsufficient', { role: t('roles.editor.name') }))
  await expect(editor.locator('input[name=quantity]')).toHaveCount(0)
  await expect(main(editor).getByRole('definition').filter({ hasText: /^7$/ })).toBeVisible()
  // What was typed is gone with the form, so nothing keeps the page open.
  await editor.goto('/app/areas')
  await expect(main(editor).getByRole('heading', { name: 'Role room' })).toBeVisible()
  await expect(button(editor, 'areas.newArea')).toHaveCount(0)
  await setRole('editor', 'editor')
})

test('sharing a filter needs an Editor', async () => {
  for (const [page, shares] of [[viewer, false], [editor, true]] as const) {
    await page.goto('/app/search?q=Role')
    await button(page, 'search.saved.save').click()
    await expect(page.getByRole('dialog').getByRole('textbox')).toBeVisible()
    await expect(page.getByRole('dialog').getByRole('switch')).toHaveCount(shares ? 1 : 0)
  }
})

test('members see roles, and only Admins change them', async () => {
  await viewer.goto('/app/inventory-settings/members')
  await expect(row(viewer, names.editor)).toContainText(t('roles.editor.name'))
  await expect(main(viewer).locator('select')).toHaveCount(0)
  await expect(row(viewer, names.editor).getByRole('button')).toHaveCount(0)
  await expect(row(viewer, names.viewer).getByRole('button')).toHaveText(t('roles.leave'))
  await expectFitsOnPhone(viewer)

  await admin.goto('/app/inventory-settings/members')
  await expectFitsOnBoth(admin)
  await look(admin, 'admin-members')
  await row(admin, names.viewer).getByRole('button').first().click()
  const dialog = admin.getByRole('dialog')
  await expect(dialog.getByRole('radio')).toHaveCount(4)
  await dialog.getByRole('radio').nth(1).check()
  await expectFitsOnPhone(admin)
  await look(admin, 'admin-role-dialog')
  await dialog.locator('button[type=submit]').click()
  await expect(row(admin, names.viewer)).toContainText(t('roles.borrower.name'))
  await setRole('viewer', 'viewer')
})

test('a role from a single sign-on group is not changed here', async () => {
  // The test server has no identity provider, so the answer of the backend is changed on its way.
  await admin.route('**/members/', async (route) => {
    const response = await route.fetch()
    const answer = await response.json()
    answer.inventory.oidc_managed = true
    answer.can_invite = false
    for (const member of answer.members) if (member.username === names.viewer) Object.assign(member, { role_from_group: true, removable: false })
    await route.fulfill({ response, json: answer })
  })
  await admin.goto('/app/inventory-settings/members')
  await expect(main(admin)).toContainText(t('roles.fromGroups'))
  await expect(row(admin, names.viewer)).toContainText(t('roles.viewer.name'))
  await expect(row(admin, names.viewer).getByRole('button')).toHaveCount(0)
  await expect(row(admin, names.editor).getByRole('button').first()).toBeVisible()
  await expectFitsOnPhone(admin)
  await look(admin, 'admin-members-sso')
  await admin.unroute('**/members/')
})

test('the last Admin stays', async () => {
  // Other tests may have left another Admin. Then this one could really step down, and all later tests would fail.
  const url = `/api/inventories/${inventory.uuid}/members/`
  const { members } = await call(admin, 'GET', url)
  const others = members.filter((member: { username: string; role: Role }) => member.role === 'admin' && member.username !== 'e2e-admin')
  for (const { uuid } of others) await call(admin, 'PATCH', `${url}${uuid}/`, { role: 'editor' })

  await admin.goto('/app/inventory-settings/members')
  const own = main(admin).getByRole('row').filter({ hasText: 'e2e-admin' })
  await own.getByRole('button').first().click()
  const dialog = admin.getByRole('dialog')
  await dialog.getByRole('radio').first().check()
  // There is a second hint if other tests left something public that belongs to this Admin.
  await expect(dialog.getByRole('status').filter({ hasText: t('roles.ownRole') })).toBeVisible()
  await dialog.locator('button[type=submit]').click()
  await expect(dialog.getByRole('alert')).toHaveText(t('apiErrors.lastInventoryAdmin'))
  await dialog.getByRole('button', { name: t('roles.cancel'), exact: true }).click()
  await expect(own).toContainText(t('roles.admin.name'))

  for (const { uuid } of others) await call(admin, 'PATCH', `${url}${uuid}/`, { role: 'admin' })
})
