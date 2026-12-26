// Areas inside areas: the pages, the sidebar, the dialogs, the pickers with their paths, deleting and the actions for
// selected entries and after a scan.
import { expect, test, type Page } from '@playwright/test'
import { has, hasText, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { button, expectFitsOnPhone, look, runSelectionAction, selectionBar } from './helpers.ts'
import { openAsMember } from './members.ts'

test.skip(!has('src/utils/areas.ts'), 'no areas inside areas')

let fixtures: Fixtures
let id: string
test.beforeEach(async ({ page }) => {
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  fixtures = new Fixtures(page, (await selectedInventory(page)).uuid)
  id = String(Date.now())
})
// The tests delete some of what they made themselves, or move it into something that goes first.
let gone: string[] = []
test.afterEach(async () => {
  await fixtures.remove(gone)
  gone = []
})

const main = (page: Page) => page.getByRole('main')
const dialog = (page: Page) => page.getByRole('dialog')
const card = (page: Page, name: string) => main(page).getByRole('heading', { name, exact: true, level: 3 })
const title = (page: Page, name: string) => main(page).getByRole('heading', { name, exact: true, level: 1 })
const parentOf = async (page: Page, uuid: string) => (await call(page, 'GET', `/api/entries/${uuid}/`)).parent as string | null
const exists = async (page: Page, uuid: string) => (await call(page, 'GET', `/api/entries/?ids=${uuid}`)).length > 0
const area = (name: string, parent?: string) => fixtures.entry(name, { type: 'area', ...(parent ? { parent } : {}) })

/** A card's menu, which opens with a right click too. */
async function cardAction(page: Page, name: string, action: 'rename' | 'delete') {
  await card(page, name).click({ button: 'right' })
  await main(page).getByRole('button', { name: t(`actions.${action}`), exact: true }).click()
  await expect(dialog(page)).toBeVisible()
}

/** A dialog of the area pages may not be wider than the screen of a phone. */
async function expectDialogFits(page: Page) {
  const size = page.viewportSize()!
  await page.setViewportSize({ width: 390, height: 844 })
  await page.waitForTimeout(300)
  const frame = (await dialog(page).boundingBox())!
  expect(frame.x).toBeGreaterThanOrEqual(0)
  expect(frame.x + frame.width).toBeLessThanOrEqual(390)
  for (const element of await dialog(page).locator('input, select, button[type=submit]').all()) {
    if (!await element.isVisible()) continue
    const box = (await element.boundingBox())!
    expect.soft(box.x + box.width).toBeLessThanOrEqual(frame.x + frame.width + 1)
  }
  await page.setViewportSize(size)
}

test('areas inside areas: create them, the tree, the overview, the paths and a rename', async ({ page }) => {
  test.setTimeout(90_000)
  const [space, hack, lab] = [`Space ${id}`, `Hack ${id}`, `Lab ${id}`]
  const spaceId = await area(space)
  await page.goto(`/app/areas/${spaceId}`)

  // A new area on an area page is inside of it.
  await main(page).getByRole('button', { name: t('areas.detail.actions.area'), exact: true }).click()
  await expect(dialog(page).locator('select[name=parent] option:checked')).toHaveText(space)
  await dialog(page).locator('input[name=name]').fill(hack)
  await expectDialogFits(page)
  await dialog(page).locator('button[type=submit]').click()
  await expect(dialog(page)).toHaveCount(0)
  await expect(main(page).getByRole('heading', { name: t('areas.detail.subAreas'), exact: true })).toBeVisible()
  await expect(card(page, hack)).toBeVisible()
  await expect(main(page)).toContainText(t('areas.detail.summarySubAreas_one', { count: 1 }))

  await card(page, hack).click()
  await expect(title(page, hack)).toBeVisible()
  await expect(main(page).getByRole('link', { name: t('areas.detail.backTo', { name: space }) })).toBeVisible()
  await main(page).getByRole('button', { name: t('areas.detail.actions.area'), exact: true }).click()
  await expect(dialog(page).locator('select[name=parent] option:checked')).toHaveText(`${space} / ${hack}`)
  await dialog(page).locator('input[name=name]').fill(lab)
  await dialog(page).locator('button[type=submit]').click()
  await expect(card(page, lab)).toBeVisible()
  await look(page, 'nested-areas-page')
  await expectFitsOnPhone(page)

  // The sidebar has them as a tree, one step further in each.
  const sidebar = page.locator('[data-slot=sidebar]')
  await sidebar.getByRole('button', { name: t('sidebar.areas'), exact: true }).click()
  for (const [name, padding] of [[space, '8px'], [hack, '24px'], [lab, '40px']]) {
    await expect(sidebar.getByRole('link', { name, exact: true })).toHaveCSS('padding-left', padding)
  }
  await expect(sidebar.getByRole('link', { name: lab, exact: true })).toHaveAttribute('title', `${space} / ${hack} / ${lab}`)
  await look(page, 'nested-areas-sidebar')

  // The overview only has the outer one.
  await page.goto('/app/areas')
  await expect(card(page, space)).toBeVisible()
  await expect(card(page, hack)).toHaveCount(0)
  await expect(card(page, lab)).toHaveCount(0)

  // Where a new article goes is named by its path.
  await page.goto(`/app/areas/${spaceId}`)
  await card(page, hack).click()
  await expect(title(page, hack)).toBeVisible()
  await page.locator('[data-floating-create-button] > button').click()
  await page.locator('[data-floating-create-button] a[href$="/articles/new"]').click()
  await expect(main(page)).toContainText(`${space} / ${hack}`)
  await expectFitsOnPhone(page)

  // A rename from the header keeps the area where it is.
  await page.goBack()
  await card(page, lab).click()
  await expect(title(page, lab)).toBeVisible()
  const labId = new URL(page.url()).pathname.split('/').pop()!
  const hackId = await parentOf(page, labId)
  await button(page, 'navActions.moreActions').click()
  await button(page, 'navActions.rename').click()
  await expect(dialog(page).locator('select[name=parent] option:checked')).toHaveText(`${space} / ${hack}`)
  await dialog(page).locator('input[name=name]').fill(`${lab} new`)
  await dialog(page).locator('button[type=submit]').click()
  await expect(title(page, `${lab} new`)).toBeVisible()
  expect(await parentOf(page, labId)).toBe(hackId)
  await expect(main(page).getByRole('link', { name: t('areas.detail.backTo', { name: hack }) })).toBeVisible()
})

test('an area moves under another one and back to the top', async ({ page }) => {
  const [north, south] = [`North ${id}`, `South ${id}`]
  const northId = await area(north)
  const southId = await area(south)
  await page.goto('/app/areas')

  await cardAction(page, south, 'rename')
  await expect(dialog(page).locator('select[name=parent] option:checked')).toHaveText(t('areas.noParentArea'))
  await expect(dialog(page).locator('select[name=parent] option', { hasText: south })).toHaveCount(0)
  await dialog(page).locator('select[name=parent]').selectOption({ label: north })
  await expectDialogFits(page)
  await dialog(page).locator('button[type=submit]').click()
  await expect(dialog(page)).toHaveCount(0)
  await expect(card(page, south)).toHaveCount(0)
  expect(await parentOf(page, southId)).toBe(northId)

  // Neither the area itself nor what is inside it can be chosen as its parent.
  await cardAction(page, north, 'rename')
  await expect(dialog(page).locator('select[name=parent] option', { hasText: north })).toHaveCount(0)
  await expect(dialog(page).locator('select[name=parent] option', { hasText: south })).toHaveCount(0)
  await page.keyboard.press('Escape')

  await page.goto(`/app/areas/${northId}`)
  await cardAction(page, south, 'rename')
  await dialog(page).locator('select[name=parent]').selectOption('')
  await dialog(page).locator('button[type=submit]').click()
  await expect(dialog(page)).toHaveCount(0)
  await expect(card(page, south)).toHaveCount(0)
  expect(await parentOf(page, southId)).toBeNull()
  await page.goto('/app/areas')
  await expect(card(page, south)).toBeVisible()
})

test('deleting an area keeps what is directly in it, or takes everything', async ({ page }) => {
  test.setTimeout(60_000)
  const [space, hack, nook, shelf, lamp] = [`Space ${id}`, `Hack ${id}`, `Nook ${id}`, `Shelf ${id}`, `Lamp ${id}`]
  const spaceId = await area(space)
  const hackId = await area(hack, spaceId)
  const nookId = await area(nook, hackId)
  const shelfId = await fixtures.entry(shelf, { type: 'shelf', parent: hackId })
  const lampId = await fixtures.entry(lamp, { parent: hackId })
  await page.goto(`/app/areas/${spaceId}`)

  await cardAction(page, hack, 'delete')
  await expect(dialog(page)).toContainText(t('areas.deleteDialog.contains', { contents: [
    t('areas.detail.summarySubAreas_one', { count: 1 }),
    t('areas.detail.summaryShelves_one', { count: 1 }),
    t('areas.detail.summaryArticles_one', { count: 1 }),
  ].join(' · ') }))
  await expect(dialog(page).locator('input[value=keep]')).toBeChecked()
  await look(page, 'nested-areas-delete')
  await expectDialogFits(page)
  await dialog(page).locator('button[type=submit]').click()
  await expect(dialog(page)).toHaveCount(0)
  await expect(card(page, hack)).toHaveCount(0)
  await expect(card(page, nook)).toBeVisible()
  await expect(card(page, lamp)).toBeVisible()
  await expect(main(page).getByText(shelf, { exact: true }).first()).toBeVisible()
  expect(await parentOf(page, shelfId)).toBe(spaceId)
  expect(await parentOf(page, nookId)).toBe(spaceId)
  gone.push(hackId)

  // With everything in it, from the header of the area.
  await call(page, 'PATCH', `/api/entries/${lampId}/`, { parent: nookId })
  await page.goto(`/app/areas/${nookId}`)
  await button(page, 'navActions.moreActions').click()
  await button(page, 'navActions.delete').click()
  await dialog(page).locator('input[value=with]').check()
  await dialog(page).locator('button[type=submit]').click()
  await expect(dialog(page)).toHaveCount(0)
  await expect(page).toHaveURL(new RegExp(`/app/areas/${spaceId}$`))
  expect(await exists(page, lampId)).toBe(false)
  gone.push(nookId, lampId)
})

test('a top-level area with a shelf in it can only go with its contents', async ({ page }) => {
  const [top, shelf] = [`Top ${id}`, `Rack ${id}`]
  const topId = await area(top)
  const shelfId = await fixtures.entry(shelf, { type: 'shelf', parent: topId })
  await page.goto('/app/areas')
  await cardAction(page, top, 'delete')
  await expect(dialog(page)).toContainText(t('areas.deleteDialog.cannotKeep'))
  await expect(dialog(page).locator('input[type=radio]')).toHaveCount(0)
  await expectDialogFits(page)
  await dialog(page).locator('button[type=submit]').click()
  await expect(dialog(page)).toHaveCount(0)
  await expect(card(page, top)).toHaveCount(0)
  expect(await exists(page, shelfId)).toBe(false)
  gone.push(topId, shelfId)
})

test('deleting an area with something lent out in a sub-area asks a second time', async ({ page }) => {
  test.skip(!has('src/utils/delete-in-use.ts') || !has('modules/loans/LoansPage.tsx'), 'nothing is lent out')
  const [outer, inner, ladder] = [`Depot ${id}`, `Corner ${id}`, `Ladder ${id}`]
  const outerId = await area(outer)
  const innerId = await area(inner, outerId)
  const ladderId = await fixtures.entry(ladder, { parent: innerId, quantity: 2 })
  await call(page, 'POST', '/api/loans/', { entry: ladderId, quantity: 1 })
  await page.goto('/app/areas')

  const questions: string[] = []
  page.on('dialog', async (question) => {
    questions.push(question.message())
    await (questions.length > 1 ? question.accept() : question.dismiss())
  })
  await cardAction(page, outer, 'delete')
  await dialog(page).locator('input[value=with]').check()
  await dialog(page).locator('button[type=submit]').click()
  await expect.poll(() => questions.length).toBe(1)
  expect(questions[0]).toContain(ladder)
  await expect(dialog(page)).toBeVisible()
  expect(await exists(page, ladderId)).toBe(true)

  // Keeping the contents doesn't ask: nothing that is in use goes.
  await dialog(page).locator('input[value=keep]').check()
  await dialog(page).locator('button[type=submit]').click()
  await expect(dialog(page)).toHaveCount(0)
  expect(questions).toHaveLength(1)
  expect(await parentOf(page, innerId)).toBeNull()
  gone.push(outerId)
})

test('selected areas move together, and are deleted with or without what is in them', async ({ page }) => {
  test.skip(!has('src/components/bulk/actions.ts'), 'there are no bulk actions')
  test.setTimeout(90_000)
  const [space, cellar, hack, make, tool, rack] = [`Space ${id}`, `Cellar ${id}`, `Hack ${id}`, `Make ${id}`, `Tool ${id}`, `Rack ${id}`]
  const spaceId = await area(space)
  const cellarId = await area(cellar)
  const hackId = await area(hack, spaceId)
  const makeId = await area(make, spaceId)
  const toolId = await fixtures.entry(tool, { parent: hackId })
  const checkbox = (name: string) => page.getByRole('checkbox', { name, exact: true })

  await page.goto(`/app/areas/${spaceId}`)
  await button(page, 'inventory.selection.start').click()
  await checkbox(hack).click()
  await checkbox(make).click()
  await runSelectionAction(page, t('bulk.move.action'))
  await dialog(page).getByRole('button', { name: t('bulk.move.place') }).click()
  await page.getByPlaceholder(t('bulk.move.search')).fill(id)
  // Areas can go to the top level or into another area, but not into themselves.
  await expect(page.getByRole('button', { name: t('areas.noParentArea'), exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: `${space} / ${hack}`, exact: true })).toHaveCount(0)
  await page.getByPlaceholder(t('bulk.move.search')).fill('')
  await expect(page.getByRole('button', { name: t('areas.noParentArea'), exact: true })).toBeVisible()
  await page.getByPlaceholder(t('bulk.move.search')).fill(id)
  await page.getByRole('button', { name: cellar, exact: true }).click()
  await dialog(page).locator('button[type=submit]').click()
  await expect(dialog(page)).toHaveCount(0)
  expect(await parentOf(page, hackId)).toBe(cellarId)
  expect(await parentOf(page, makeId)).toBe(cellarId)
  await expect(card(page, hack)).toHaveCount(0)

  // Deleting a sub-area keeps what is in it, unless chosen otherwise.
  await page.goto(`/app/areas/${cellarId}`)
  await button(page, 'inventory.selection.start').click()
  await checkbox(hack).click()
  await runSelectionAction(page, t('actions.delete'))
  const areaContents = dialog(page).getByLabel(t('bulk.delete.areaContents'))
  await expect(areaContents).toHaveValue('keep')
  await look(page, 'nested-areas-bulk-delete')
  await expectDialogFits(page)
  await dialog(page).locator('button[type=submit]').click()
  await expect(dialog(page)).toHaveCount(0)
  await expect(card(page, hack)).toHaveCount(0)
  await expect(card(page, tool)).toBeVisible()
  expect(await parentOf(page, toolId)).toBe(cellarId)
  gone.push(hackId)

  // At the top level, a shelf couldn't stay.
  const rackId = await fixtures.entry(rack, { type: 'shelf', parent: cellarId })
  await page.goto('/app/areas')
  await button(page, 'inventory.selection.start').click()
  await checkbox(cellar).click()
  // With several areas it is all or nothing, which the dialog says.
  await checkbox(space).click()
  await runSelectionAction(page, t('actions.delete'))
  await expect(dialog(page)).toContainText(t('bulk.delete.areasCannotKeep'))
  await expect(dialog(page).getByLabel(t('bulk.delete.areaContents'))).toHaveCount(0)
  await expectDialogFits(page)
  await page.keyboard.press('Escape')
  await expect(dialog(page)).toHaveCount(0)
  await checkbox(space).click()
  await runSelectionAction(page, t('actions.delete'))
  await expect(dialog(page)).toContainText(t('areas.deleteDialog.cannotKeep'))
  await expect(dialog(page).getByLabel(t('bulk.delete.areaContents'))).toHaveCount(0)
  await expectDialogFits(page)
  await dialog(page).locator('button[type=submit]').click()
  await expect(dialog(page)).toHaveCount(0)
  expect(await exists(page, rackId)).toBe(false)
  expect(await exists(page, makeId)).toBe(false)
  gone.push(cellarId, rackId, makeId, toolId)
  await expect(selectionBar(page)).toHaveCount(0)
})

test('the search and the dialogs name areas by their path', async ({ page }) => {
  const [space, hack, shelf, crate] = [`Space ${id}`, `Hack ${id}`, `Board ${id}`, `Crate ${id}`]
  const spaceId = await area(space)
  const hackId = await area(hack, spaceId)
  await fixtures.entry(shelf, { type: 'shelf', parent: hackId })
  const crateId = await fixtures.entry(crate, { type: 'box', parent: hackId })
  const path = `${space} / ${hack}`

  if (hasText('search.more.title')) {
    await page.goto('/app/search')
    await button(page, 'search.more.title').click()
    await page.getByLabel(t('search.more.area'), { exact: true }).selectOption({ label: path })
    await expect(main(page).getByRole('heading', { name: crate, exact: true })).toBeVisible()
    await page.getByLabel(t('search.more.area'), { exact: true }).selectOption({ label: space })
    await expect(main(page).getByRole('heading', { name: crate, exact: true })).toBeVisible()
  }

  // The dialog of a shelf and the one of a box.
  await page.goto(`/app/areas/${hackId}`)
  await main(page).getByTitle(t('areas.detail.renameShelf'), { exact: true }).click()
  await expect(dialog(page).locator('select[name=area] option:checked')).toHaveText(path)
  await expectDialogFits(page)
  await page.keyboard.press('Escape')
  await page.goto(`/app/boxes/${crateId}`)
  await button(page, 'boxes.editBox').click()
  await expect(dialog(page).locator('select[name=area] option:checked')).toHaveText(path)
  await page.keyboard.press('Escape')

  // And the page of the codes.
  await page.goto('/app/codemanagement')
  await expect(main(page)).toContainText(path)
})

test('long names of areas inside each other fit on a phone', async ({ page }) => {
  const long = 'A very long name of a room in a workshop with many things'
  const outerId = await area(`${long} ${id}`)
  const middleId = await area(`Inside: ${long} ${id}`, outerId)
  const innerId = await area(`Deeper: ${long} ${id}`, middleId)
  await page.goto(`/app/areas/${middleId}`)
  await expect(card(page, `Deeper: ${long} ${id}`)).toBeVisible()
  await expectFitsOnPhone(page)
  await cardAction(page, `Deeper: ${long} ${id}`, 'rename')
  await expectDialogFits(page)
  await page.keyboard.press('Escape')
  await page.goto(`/app/areas/${innerId}`)
  await expect(title(page, `Deeper: ${long} ${id}`)).toBeVisible()
  await expectFitsOnPhone(page)

  // The pages of an article name the whole path where the area is chosen.
  const path = `${long} ${id} / Inside: ${long} ${id} / Deeper: ${long} ${id}`
  const articleId = await fixtures.entry(`Deep thing ${id}`, { parent: innerId })
  await page.goto(`/app/articles/${articleId}`)
  await expect(page.locator('select[name=area] option:checked')).toHaveText(path)
  await expectFitsOnPhone(page)
  await page.goto(`/app/areas/${innerId}/articles/new`)
  await expect(main(page)).toContainText(path)
  await look(page, 'nested-areas-long-create')
  await expectFitsOnPhone(page)
  gone.push(articleId)
})

test('an area moves after a scan', async ({ page }) => {
  test.skip(!has('src/components/scan/ScanFlow.tsx'), 'no actions after a scan')
  const [from, to, thing] = [`From ${id}`, `To ${id}`, `Thing ${id}`]
  const fromId = await area(from)
  const toId = await area(to)
  const thingId = await area(thing, fromId)
  const identifier = async (uuid: string) => (await call(page, 'GET', `/api/entries/${uuid}/`)).identifier as string
  const scan = async (uuid: string) => {
    await expect(page.getByRole('textbox', { name: t('barcodeInput.label') })).toBeFocused()
    await page.keyboard.type(await identifier(uuid))
    await page.keyboard.press('Enter')
  }
  const sheet = page.locator('[data-slot=sheet-content]')

  await page.goto('/app/codemanagement')
  await button(page, 'manageCodes.useExternalBarcodeScanner').click()
  await scan(thingId)
  await expect(sheet).toContainText(from)
  await sheet.getByRole('button', { name: t('scanActions.move'), exact: true }).click()
  await scan(toId)
  await expect(page.getByRole('list', { name: t('scanActions.results') }).getByRole('listitem').first()).toContainText(to)
  expect(await parentOf(page, thingId)).toBe(toId)
  gone.push(thingId)
})

test('a Viewer sees the areas inside an area without anything to change them', async ({ page, browser }) => {
  test.skip(!has('src/hooks/use-can.ts'), 'no roles for members')
  const [space, hack] = [`Space ${id}`, `Hack ${id}`]
  const spaceId = await area(space)
  await area(hack, spaceId)

  const viewer = await openAsMember(browser, page, `nested-viewer-${id}`, 'viewer')
  await viewer.goto(`/app/areas/${spaceId}`)
  await expect(card(viewer, hack)).toBeVisible()
  await expect(main(viewer).getByRole('button', { name: t('areas.detail.actions.area'), exact: true })).toHaveCount(0)
  await expect(main(viewer).getByRole('button', { name: t('actions.actionsFor', { label: hack }), exact: true })).toHaveCount(0)
  await card(viewer, hack).click({ button: 'right' })
  await expect(main(viewer).getByRole('button', { name: t('actions.delete'), exact: true })).toHaveCount(0)
  await card(viewer, hack).click()
  await expect(title(viewer, hack)).toBeVisible()
  await expect(main(viewer).getByRole('link', { name: t('areas.detail.backTo', { name: space }) })).toBeVisible()
  await button(viewer, 'navActions.moreActions').click()
  await expect(viewer.getByText(t('navActions.noActions'))).toBeVisible()
  await viewer.context().close()
})

test('a sub-area starts with a template', async ({ page }) => {
  test.skip(!has('src/components/inventory/new-container-fields.tsx'), 'no templates')
  const space = `Space ${id}`
  const spaceId = await area(space)
  await fixtures.create('entry-templates', { type: 'area', name: `Rooms ${id}`, entry_name: `Room ${id}`, description: 'Dry' })
  await page.goto(`/app/areas/${spaceId}`)
  await main(page).getByRole('button', { name: t('areas.detail.actions.area'), exact: true }).click()
  await button(page, 'templates.template').click()
  await dialog(page).last().getByRole('button', { name: `Rooms ${id}`, exact: true }).click()
  await expect(dialog(page).locator('input[name=name]')).toHaveValue(`Room ${id}`)
  await dialog(page).locator('button[type=submit]').click()
  await expect(dialog(page)).toHaveCount(0)
  await expect(card(page, `Room ${id}`)).toBeVisible()
  const rooms = await call(page, 'GET', `/api/entries/?within=${spaceId}`)
  const room = rooms.find((entry: { name: string }) => entry.name === `Room ${id}`)
  expect([room.parent, room.description]).toEqual([spaceId, 'Dry'])
})
