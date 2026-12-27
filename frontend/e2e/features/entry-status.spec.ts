import { expect, test, type Page } from '@playwright/test'
import { day, has, hasText, t } from '../support.ts'
import { Fixtures, call, selectedInventory } from './api.ts'
import { button, expectFitsOnBoth, expectNoSidewaysScrolling, look, runSelectionAction, selectionBar } from './helpers.ts'
import { openAsMember } from './members.ts'

test.skip(!has('src/utils/entry-status.ts'), 'entries have no status')

let things: Fixtures
let id: string
test.beforeEach(async ({ page }) => {
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  things = new Fixtures(page, (await selectedInventory(page)).uuid)
  id = String(Date.now())
})
test.afterEach(() => things.remove())

const PATHS = { area: 'areas', shelf: 'shelves', box: 'boxes', article: 'articles' }
const name = (status: string) => t(`entryStatus.names.${status}`)
const dialogOf = (page: Page) => page.getByRole('dialog')
const statusField = (page: Page) => dialogOf(page).getByRole('combobox', { name: t('entryStatus.status'), exact: true })
const contentsField = (page: Page) => dialogOf(page).locator('select').nth(1)
const submit = (page: Page) => dialogOf(page).locator('button[type=submit]')
const banner = (page: Page) => page.locator('main').getByRole('status').filter({ hasText: /./ })
const heading = (page: Page, text: string) => page.locator('main').getByRole('heading', { name: text, exact: true })
const entryOf = (page: Page, uuid: string) => call(page, 'GET', `/api/entries/${uuid}/`)
const setStatus = (page: Page, uuid: string, status: string, more: object = {}) => call(page, 'POST', `/api/entries/${uuid}/status/`, { status, ...more })

async function save(page: Page) {
  await expect(submit(page)).toBeEnabled()
  await submit(page).click()
  await expect(dialogOf(page)).toHaveCount(0)
}

/** The dialog from the menu of the open page. */
async function openFromPage(page: Page, type: string) {
  if (type === 'article') {
    await button(page, 'articles.page.moreActions').click()
    await page.getByRole('menuitem', { name: t('entryStatus.change') }).click()
  } else {
    await button(page, 'navActions.moreActions').click()
    await button(page, 'entryStatus.change').click()
  }
  await expect(statusField(page)).toBeVisible()
}

for (const type of ['article', 'box', 'shelf', 'area'] as const) {
  test(`archive the open ${type} and set it back to active`, async ({ page }) => {
    const area = await things.entry(`Room ${id}`, { type: 'area' })
    const uuid = await things.entry(`Thing ${id}`, { type, ...(type === 'area' ? {} : { parent: area }) })
    await page.goto(`/app/${PATHS[type]}/${uuid}`)
    await openFromPage(page, type)
    await expect(submit(page)).toBeDisabled()
    await statusField(page).selectOption('sold')
    await expect(dialogOf(page).locator('input[type=date]')).toHaveValue(day(0))
    await dialogOf(page).locator('input[type=date]').fill('2025-03-04')
    await dialogOf(page).getByLabel(t('entryStatus.note'), { exact: true }).fill('Online, for 40 €')
    await expectFitsOnBoth(page)
    if (type === 'article') await look(page, 'status-dialog')
    await save(page)

    await expect(banner(page).filter({ hasText: name('sold') })).toContainText('Online, for 40 €')
    await expect(banner(page).filter({ hasText: name('sold') })).toContainText('2025')
    await expectFitsOnBoth(page)
    if (type === 'article' || type === 'area') await look(page, `status-banner-${type}`)
    expect(await entryOf(page, uuid)).toMatchObject({ status: 'sold', status_on: '2025-03-04', status_note: 'Online, for 40 €', archived: true })

    await button(page, 'entryStatus.setActive').click()
    await expect(statusField(page)).toHaveValue('active')
    await save(page)
    await expect(button(page, 'entryStatus.setActive')).toHaveCount(0)
    expect(await entryOf(page, uuid)).toMatchObject({ status: 'active', status_on: null, status_note: '', archived: false })
  })
}

test('from a card: broken stays in the list, lost leaves it', async ({ page }) => {
  const area = await things.entry(`Room ${id}`, { type: 'area' })
  const lamp = await things.entry(`Lamp ${id}`, { parent: area })
  await page.goto(`/app/areas/${area}`)
  const open = async () => {
    await heading(page, `Lamp ${id}`).click({ button: 'right' })
    await page.locator('main').getByRole('button', { name: t('entryStatus.change'), exact: true }).click()
    await expect(statusField(page)).toBeVisible()
  }
  await open()
  await statusField(page).selectOption('broken')
  await expect(dialogOf(page).locator('input[type=date]')).toHaveValue('')
  // Typing, clicking and dragging in the dialog don't reach the card below it.
  const note = dialogOf(page).getByLabel(t('entryStatus.note'), { exact: true })
  await note.click()
  await note.pressSequentially('Cable is loose')
  await note.press('Home')
  await expect(note).toHaveValue('Cable is loose')
  const box = (await dialogOf(page).boundingBox())!
  await page.mouse.move(box.x + 20, box.y + 20)
  await page.mouse.down()
  await page.mouse.move(box.x + 120, box.y + 120, { steps: 5 })
  await page.mouse.up()
  await expect(dialogOf(page)).toBeVisible()
  await expect(page).toHaveURL(new RegExp(`/app/areas/${area}$`))
  await save(page)
  await expect(page).toHaveURL(new RegExp(`/app/areas/${area}$`))
  await expect(page.locator('main').getByText(name('broken'), { exact: true })).toBeVisible()
  await expect(heading(page, `Lamp ${id}`)).toBeVisible()

  await open()
  await expect(statusField(page)).toHaveValue('broken')
  await statusField(page).selectOption('lost')
  await save(page)
  await expect(heading(page, `Lamp ${id}`)).toHaveCount(0)
  const archived = page.locator('details').filter({ hasText: t('entryStatus.archivedHere_one', { count: 1 }) })
  await archived.locator('summary').click()
  await expect(archived).toContainText(name('lost'))
  await expectFitsOnBoth(page)
  await look(page, 'status-archived-here')
  await archived.getByRole('link', { name: `Lamp ${id}` }).click()
  await expect(page).toHaveURL(new RegExp(`/app/articles/${lamp}$`))
  await expect(banner(page).filter({ hasText: name('lost') })).toBeVisible()
})

test('for a selection, which ends afterwards', async ({ page }) => {
  const area = await things.entry(`Room ${id}`, { type: 'area' })
  const uuids = []
  for (const thing of ['Saw', 'Drill', 'Vice']) uuids.push(await things.entry(`${thing} ${id}`, { parent: area }))
  await page.goto(`/app/areas/${area}`)
  await button(page, 'inventory.selection.start').click()
  for (const thing of ['Saw', 'Drill']) await page.getByRole('checkbox', { name: `${thing} ${id}`, exact: true }).click()
  await runSelectionAction(page, t('entryStatus.change'))
  await expect(dialogOf(page)).toContainText(t('entryStatus.description_other', { count: 2 }))
  await statusField(page).selectOption('given_away')
  await expectFitsOnBoth(page)
  await save(page)
  await expect(selectionBar(page)).toHaveCount(0)
  for (const thing of ['Saw', 'Drill']) await expect(heading(page, `${thing} ${id}`)).toHaveCount(0)
  await expect(heading(page, `Vice ${id}`)).toBeVisible()
  await expect(page.getByText(t('entryStatus.archivedHere_other', { count: 2 }))).toBeVisible()
  expect((await entryOf(page, uuids[0])).status).toBe('given_away')

  // The history says what it was and what it is.
  await page.goto(`/app/articles/${uuids[0]}`)
  await page.getByRole('button', { name: new RegExp(`^${t('history.title')}`) }).click()
  await expect(page.locator('main')).toContainText(t('history.togetherWith_one', { count: 1 }))
  await expect(page.locator('main')).toContainText(name('active'))
})

test('the contents of a sold box move up, or are sold with it and come back with it', async ({ page }) => {
  const area = await things.entry(`Room ${id}`, { type: 'area' })
  const shelf = await things.entry(`Shelf ${id}`, { type: 'shelf', parent: area })
  const box = await things.entry(`Box ${id}`, { type: 'box', parent: shelf })
  const cup = await things.entry(`Cup ${id}`, { parent: box })
  await page.goto(`/app/boxes/${box}`)
  await openFromPage(page, 'box')
  await statusField(page).selectOption('sold')
  await expect(contentsField(page)).toHaveValue('move_up')
  await expectFitsOnBoth(page)
  await save(page)
  await expect(heading(page, `Cup ${id}`)).toHaveCount(0)
  expect(await entryOf(page, cup)).toMatchObject({ parent: shelf, status: 'active' })

  await button(page, 'entryStatus.setActive').click()
  await save(page)
  await call(page, 'PATCH', `/api/entries/${cup}/`, { parent: box })
  await page.reload()
  await openFromPage(page, 'box')
  await statusField(page).selectOption('sold')
  await contentsField(page).selectOption('along')
  await save(page)
  await expect(page.getByText(t('entryStatus.archivedHere_one', { count: 1 }))).toBeVisible()
  expect(await entryOf(page, cup)).toMatchObject({ parent: box, status: 'sold' })

  await button(page, 'entryStatus.setActive').click()
  await expect(contentsField(page)).toHaveValue('along')
  await save(page)
  await expect(heading(page, `Cup ${id}`)).toBeVisible()
  expect(await entryOf(page, cup)).toMatchObject({ parent: box, status: 'active' })
})

test('the boxes of an area at the top can only go along', async ({ page }) => {
  const area = await things.entry(`Garden house ${id}`, { type: 'area' })
  await things.entry(`Box ${id}`, { type: 'box', parent: area })
  await page.goto(`/app/areas/${area}`)
  await openFromPage(page, 'area')
  await statusField(page).selectOption('disposed')
  await expect(dialogOf(page)).toContainText(t('entryStatus.contents.onlyAlong_one', { count: 1 }))
  await expect(dialogOf(page).locator('select')).toHaveCount(1)
  await save(page)
  await page.goto('/app/areas')
  await expect(heading(page, 'Garage')).toBeVisible()
  await expect(heading(page, `Garden house ${id}`)).toHaveCount(0)
  const archived = page.locator('details').filter({ hasText: `Garden house ${id}` })
  await archived.locator('summary').click()
  await expect(archived.getByRole('link', { name: `Garden house ${id}` })).toBeVisible()
})

test('something lent asks first, something reserved is refused', async ({ page }) => {
  const area = await things.entry(`Room ${id}`, { type: 'area' })
  const ladder = await things.entry(`Ladder ${id}`, { parent: area })
  const tent = await things.entry(`Tent ${id}`, { parent: area })
  await call(page, 'POST', '/api/loans/', { entry: ladder, quantity: 1 })
  await call(page, 'POST', '/api/loans/reservations/', { entry: tent, quantity: 1, starts_on: day(2), ends_on: day(3), notes: '' })

  await page.goto(`/app/articles/${tent}`)
  await openFromPage(page, 'article')
  await statusField(page).selectOption('lost')
  await expect(dialogOf(page).getByRole('alert')).toContainText(t('deleteInUse.reserved', { names: `Tent ${id}` }))
  await expect(submit(page)).toBeDisabled()
  await expectFitsOnBoth(page)

  await page.goto(`/app/articles/${ladder}`)
  await openFromPage(page, 'article')
  await statusField(page).selectOption('lost')
  await expect(dialogOf(page)).toContainText(t('deleteInUse.lent', { names: `Ladder ${id}` }))
  await expect(submit(page)).toBeDisabled()
  await dialogOf(page).getByRole('checkbox').check()
  await expectFitsOnBoth(page)
  await look(page, 'status-lent')
  await save(page)
  await expect(banner(page).filter({ hasText: name('lost') })).toBeVisible()

  // In a selection, the one that is promised can be left out.
  await page.goto(`/app/areas/${area}`)
  const rope = await things.entry(`Rope ${id}`, { parent: area })
  await page.reload()
  await button(page, 'inventory.selection.start').click()
  for (const thing of ['Tent', 'Rope']) await page.getByRole('checkbox', { name: `${thing} ${id}`, exact: true }).click()
  await runSelectionAction(page, t('entryStatus.change'))
  await statusField(page).selectOption('lost')
  await expect(submit(page)).toBeEnabled()
  await submit(page).click()
  await dialogOf(page).getByRole('button', { name: t('bulk.deselect_one', { count: 1 }) }).click()
  await save(page)
  expect((await entryOf(page, rope)).status).toBe('lost')
  expect((await entryOf(page, tent)).status).toBe('active')
})

test('something that was in a box that is gone goes to a new place', async ({ page }) => {
  const area = await things.entry(`Room ${id}`, { type: 'area' })
  const other = await things.entry(`Cellar ${id}`, { type: 'area' })
  const box = await things.entry(`Box ${id}`, { type: 'box', parent: area })
  const book = await things.entry(`Book ${id}`, { parent: area })
  await setStatus(page, area, 'given_away', { contents: 'along' })

  // Nothing new goes into it.
  await page.goto(`/app/areas/${area}`)
  await expect(button(page, 'entryStatus.setActive')).toBeVisible()
  await expect(button(page, 'areas.detail.actions.box')).toHaveCount(0)
  await expect(page.locator('[data-floating-create-button]')).toHaveCount(0)

  // What is in it can still be changed there, and says that its place is archived.
  await page.goto(`/app/articles/${book}`)
  await expect(page.locator('select[name=area]')).toHaveValue(area)
  await expect(page.locator('select[name=area] option:checked')).toHaveText(t('entryStatus.archivedPlace'))
  await page.locator('input[name=quantity]').fill('3')
  await page.locator('button[form=article-details-form]').click()
  await expect.poll(async () => (await entryOf(page, book)).quantity).toBe(3)
  expect(await entryOf(page, book)).toMatchObject({ parent: area, status: 'given_away' })

  await page.goto(`/app/boxes/${box}`)
  await button(page, 'entryStatus.setActive').click()
  await expect(dialogOf(page)).toContainText(t('entryStatus.needPlace', { names: `Box ${id}` }))
  await expect(submit(page)).toBeDisabled()
  await dialogOf(page).getByRole('button', { name: t('bulk.move.place') }).click()
  await page.getByPlaceholder(t('bulk.move.search')).fill(id)
  await expect(page.getByRole('button', { name: `Room ${id}`, exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: `Cellar ${id}`, exact: true }).click()
  await expectFitsOnBoth(page)
  await save(page)
  expect(await entryOf(page, box)).toMatchObject({ parent: other, status: 'active' })
})

test('the search says that archived entries match, and filters by status', async ({ page }) => {
  const area = await things.entry(`Room ${id}`, { type: 'area' })
  await things.entry(`Ball ${id} red`, { parent: area })
  const blue = await things.entry(`Ball ${id} blue`, { parent: area })
  await setStatus(page, blue, 'sold', { date: '2025-03-04', note: 'Flea market' })
  await page.goto(`/app/search?q=Ball+${id}`)
  await expect(heading(page, `Ball ${id} red`)).toBeVisible()
  await expect(heading(page, `Ball ${id} blue`)).toHaveCount(0)
  await expectFitsOnBoth(page)
  await page.getByRole('button', { name: t('entryStatus.archivedMatch_one', { count: 1 }) }).click()
  await expect(heading(page, `Ball ${id} blue`)).toBeVisible()
  await expect(page.locator('main').getByText(name('sold'), { exact: true }).first()).toBeVisible()

  // The filter shows its choices with numbers, and stays after loading the page again.
  await page.goto(`/app/search?q=Ball+${id}&status=sold`)
  const group = page.getByRole('group', { name: t('entryStatus.status'), exact: true })
  await expect(group.getByRole('button', { name: `${name('sold')} (1)` })).toHaveAttribute('aria-pressed', 'true')
  await expect(heading(page, `Ball ${id} red`)).toHaveCount(0)
  await expectFitsOnBoth(page)
  await look(page, 'status-search')
  await group.getByRole('button', { name: `${name('active')} (1)` }).click()
  await expect(heading(page, `Ball ${id} red`)).toBeVisible()
  await expect(heading(page, `Ball ${id} blue`)).toBeVisible()
  await page.reload()
  await expect(heading(page, `Ball ${id} blue`)).toBeVisible()
  await expectNoSidewaysScrolling(page)

  // The table can show when and why.
  await page.goto(`/app/search?q=Ball+${id}&status=sold&view=table`)
  await button(page, 'search.table.choose').click()
  for (const column of ['status', 'status_on', 'status_note']) await page.getByRole('checkbox', { name: t(`search.table.columns.${column}`), exact: true }).check()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('cell', { name: 'Flea market', exact: true })).toBeVisible()
  await expect(page.getByRole('cell', { name: /2025/ })).toBeVisible()
  await expectNoSidewaysScrolling(page)
  for (const column of ['status', 'status_on', 'status_note']) {
    await button(page, 'search.table.choose').click()
    await page.getByRole('checkbox', { name: t(`search.table.columns.${column}`), exact: true }).uncheck()
    await page.keyboard.press('Escape')
  }
})

test('a Viewer sees the status and changes nothing', async ({ page, browser }) => {
  const area = await things.entry(`Room ${id}`, { type: 'area' })
  const vase = await things.entry(`Vase ${id}`, { parent: area })
  const box = await things.entry(`Box ${id}`, { type: 'box', parent: area })
  await setStatus(page, vase, 'broken', { note: 'Fell down' })
  await setStatus(page, box, 'lost')
  const viewer = await openAsMember(browser, page, `status-viewer-${id}`, 'viewer')
  await viewer.goto(`/app/articles/${vase}`)
  await expect(banner(viewer).filter({ hasText: name('broken') })).toContainText('Fell down')
  await expect(button(viewer, 'entryStatus.setActive')).toHaveCount(0)
  await expect(button(viewer, 'articles.page.moreActions')).toHaveCount(0)
  await viewer.goto(`/app/boxes/${box}`)
  await expect(banner(viewer).filter({ hasText: name('lost') })).toBeVisible()
  await button(viewer, 'navActions.moreActions').click()
  await expect(button(viewer, 'entryStatus.change')).toHaveCount(0)
  await viewer.context().close()
})

test.describe('after a scan', () => {
  test.skip(!hasText('entryStatus.hadBefore'), 'a scan says nothing about the status')

  const sheet = (page: Page) => page.locator('[data-slot=sheet-content]')
  // Modules have a status in the sheet as well.
  const notice = (page: Page) => sheet(page).getByRole('status').filter({ hasText: /./ }).first()
  async function scan(page: Page, code: string) {
    await page.goto('/app/codemanagement')
    await button(page, 'manageCodes.useExternalBarcodeScanner').click()
    await expect(page.getByRole('textbox', { name: t('barcodeInput.label') })).toBeFocused()
    await page.keyboard.type(code)
    await page.keyboard.press('Enter')
    await expect(sheet(page)).toBeVisible()
  }

  test('something archived says so, and only becomes active again', async ({ page }) => {
    const area = await things.entry(`Room ${id}`, { type: 'area' })
    const torch = await things.entry(`Torch ${id}`, { parent: area })
    await setStatus(page, torch, 'lost', { note: 'On the campsite' })
    const { identifier } = await entryOf(page, torch)
    await scan(page, identifier)
    await expect(notice(page)).toContainText(name('lost'))
    await expect(notice(page)).toContainText('On the campsite')
    for (const key of ['scanActions.take', 'scanActions.move']) await expect(sheet(page).getByRole('button', { name: t(key), exact: true })).toHaveCount(0)
    await expect(sheet(page).getByRole('button', { name: t('scanActions.open') })).toBeVisible()
    await expectFitsOnBoth(page)
    await look(page, 'status-scan')
    await sheet(page).getByRole('button', { name: t('entryStatus.setActive'), exact: true }).click()
    // The dialog of the scanner below it has a button of this kind, too.
    await page.getByRole('dialog', { name: t('entryStatus.change') }).getByRole('button', { name: t('actions.save'), exact: true }).click()
    // The sheet stays open, now with everything that can be done.
    await expect(sheet(page).getByRole('button', { name: t('scanActions.move'), exact: true })).toBeVisible()
    await expect(sheet(page).getByRole('button', { name: t('entryStatus.setActive'), exact: true })).toHaveCount(0)
    expect((await entryOf(page, torch)).status).toBe('active')
    await sheet(page).getByRole('button', { name: t('scanActions.take'), exact: true }).click()
    await expect.poll(async () => (await entryOf(page, torch)).quantity).toBe(0)
  })

  test('something broken can still be used, and says that it is broken', async ({ page }) => {
    const area = await things.entry(`Room ${id}`, { type: 'area' })
    const torch = await things.entry(`Torch ${id}`, { parent: area })
    await setStatus(page, torch, 'broken')
    await scan(page, (await entryOf(page, torch)).identifier)
    await expect(notice(page)).toContainText(name('broken'))
    await expect(sheet(page).getByRole('button', { name: t('scanActions.move'), exact: true })).toBeVisible()
    await expectNoSidewaysScrolling(page)
  })

  test('a new article with a barcode that was there before says so', async ({ page }) => {
    const area = await things.entry(`Room ${id}`, { type: 'area' })
    const code = `OLD-${id}`
    const radio = await things.entry(`Radio ${id}`, { parent: area, barcodes_input: [{ kind: 'other', value: code }] })
    await setStatus(page, radio, 'sold', { date: '2025-03-04' })
    await page.goto(`/app/areas/${area}/articles/new`)
    await button(page, 'articles.page.barcodes.add').click()
    await page.locator('main').getByRole('textbox', { name: t('articles.page.barcodes.value') }).last().fill(code)
    const hint = page.getByRole('status').filter({ hasText: t('entryStatus.hadBefore') })
    await expect(hint).toContainText(`Radio ${id}`)
    await expect(hint).toContainText('2025')
    await expectFitsOnBoth(page)
    await expect(hint.getByRole('link', { name: `Radio ${id}` })).toHaveAttribute('href', `/app/articles/${radio}`)
  })
})
