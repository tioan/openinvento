import { expect, test, type Page } from '@playwright/test'
import { has, hasText, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { button, createCollection, expectFitsOnBoth, openSelectionAction, runSelectionAction, selectionBar } from './helpers.ts'

test.skip(!has('src/components/bulk/actions.ts'), 'there are no bulk actions')

let fixtures: Fixtures
let id: string
test.beforeEach(async ({ page }) => {
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  fixtures = new Fixtures(page, (await selectedInventory(page)).uuid)
  id = String(Date.now())
})
test.afterEach(() => fixtures.remove())

const heading = (page: Page, name: string) => page.getByRole('heading', { name: `${name} ${id}`, exact: true })
const checkbox = (page: Page, name: string) => page.getByRole('checkbox', { name: `${name} ${id}`, exact: true })
const expectSelected = (page: Page, number: number) =>
  expect(selectionBar(page).getByRole('status')).toHaveText(t(`inventory.selection.count_${number === 1 ? 'one' : 'other'}`, { count: number }))
const entryOf = async (page: Page, uuid: string) => (await call(page, 'GET', `/api/entries/?ids=${uuid}`))[0]

async function choosePlace(page: Page, name: string) {
  await page.getByRole('dialog').getByRole('button', { name: t('bulk.move.place') }).click()
  await page.getByPlaceholder(t('bulk.move.search')).fill(name)
  await page.getByRole('button', { name, exact: true }).click()
}

/** An area with a shelf, two boxes in each other and three articles, and a second area. */
async function makeShed() {
  const shed = await fixtures.entry(`Shed ${id}`, { type: 'area' })
  const cellar = await fixtures.entry(`Cellar ${id}`, { type: 'area' })
  const shelf = await fixtures.entry(`Shelf ${id}`, { type: 'shelf', parent: shed })
  const crate = await fixtures.entry(`Crate ${id}`, { type: 'box', parent: shed })
  const tin = await fixtures.entry(`Tin ${id}`, { type: 'box', parent: crate })
  const drill = await fixtures.entry(`Drill ${id}`, { parent: shed })
  const saw = await fixtures.entry(`Saw ${id}`, { parent: shed })
  const nails = await fixtures.entry(`Nails ${id}`, { parent: shelf })
  const screws = await fixtures.entry(`Screws ${id}`, { parent: tin })
  return { shed, cellar, shelf, crate, tin, drill, saw, nails, screws }
}

test('move the selected entries, with what is in their boxes', async ({ page }) => {
  const made = await makeShed()
  await page.goto(`/app/areas/${made.shed}`)
  await button(page, 'inventory.selection.start').click()
  // "Select all" leaves out the shelf.
  await selectionBar(page).getByRole('button', { name: t('inventory.selection.all') }).click()
  await expectSelected(page, 4)
  await expect(checkbox(page, 'Shelf')).not.toBeChecked()

  // A shelf can only be in an area.
  await checkbox(page, 'Shelf').click()
  await runSelectionAction(page, t('bulk.move.action'))
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: t('bulk.move.place') }).click()
  await page.getByPlaceholder(t('bulk.move.search')).fill(id)
  await expect(page.getByRole('button', { name: new RegExp(`${id}$`) }).filter({ hasText: '/' })).toHaveCount(0)
  await page.getByRole('button', { name: `Cellar ${id}`, exact: true }).click()
  await dialog.getByRole('button', { name: t('actions.cancel') }).click()
  await expectSelected(page, 5)
  await checkbox(page, 'Shelf').click()

  // Neither the selected box nor what is in it is a place.
  await runSelectionAction(page, t('bulk.move.action'))
  await dialog.getByRole('button', { name: t('bulk.move.place') }).click()
  await page.getByPlaceholder(t('bulk.move.search')).fill(id)
  await expect(page.getByRole('button', { name: `Shed ${id} / Shelf ${id}`, exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: new RegExp(`Crate ${id}`) })).toHaveCount(0)
  await page.getByRole('button', { name: `Cellar ${id}`, exact: true }).click()
  await expectFitsOnBoth(page)
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  await expect(selectionBar(page)).toHaveCount(0)
  await expect(heading(page, 'Drill')).toHaveCount(0)

  await page.goto(`/app/areas/${made.cellar}`)
  for (const name of ['Drill', 'Saw', 'Nails', 'Crate']) await expect(heading(page, name)).toBeVisible()
  expect((await entryOf(page, made.tin)).parent).toBe(made.crate)
  expect((await entryOf(page, made.screws)).parent).toBe(made.tin)

  // The history says that this was one action.
  await page.goto(`/app/articles/${made.drill}`)
  await page.getByRole('button', { name: new RegExp(`^${t('history.title')}`) }).click()
  await expect(page.getByText(t('history.togetherWith_other', { count: 3 }))).toBeVisible()
  await expectFitsOnBoth(page)
})

test('articles can also go to no place', async ({ page }) => {
  const made = await makeShed()
  await page.goto(`/app/areas/${made.shed}`)
  await button(page, 'inventory.selection.start').click()
  await heading(page, 'Drill').click()
  await runSelectionAction(page, t('bulk.move.action'))
  await choosePlace(page, t('bulk.move.noPlace'))
  await page.getByRole('dialog').locator('button[type=submit]').click()
  await expect(heading(page, 'Drill')).toHaveCount(0)
  expect((await entryOf(page, made.drill)).parent).toBeNull()
})

test('change the tags of the selected entries', async ({ page }) => {
  const made = await makeShed()
  const metal = await fixtures.create('tags', { name: `Metal ${id}`, color: '#336699' })
  const old = await fixtures.create('tags', { name: `Old ${id}`, color: '#993333' })
  await call(page, 'PATCH', `/api/entries/${made.drill}/`, { tags: [old] })
  await call(page, 'PATCH', `/api/entries/${made.saw}/`, { tags: [metal] })

  await page.goto(`/app/areas/${made.shed}`)
  await button(page, 'inventory.selection.start').click()
  await heading(page, 'Drill').click()
  await heading(page, 'Saw').click()
  await runSelectionAction(page, t('bulk.tags.action'))
  const dialog = page.getByRole('dialog')
  const submit = dialog.locator('button[type=submit]')
  await expect(submit).toBeDisabled()
  const add = dialog.getByRole('button', { name: t('bulk.tags.add', { name: `Metal ${id}` }) })
  await add.click()
  await expect(add).toHaveAttribute('aria-pressed', 'true')
  await dialog.getByRole('button', { name: t('bulk.tags.remove', { name: `Old ${id}` }) }).click()
  await expectFitsOnBoth(page)
  await submit.click()

  // The selection stays, for a second action. The saw had the tag already.
  await expect(dialog).toHaveCount(0)
  await expectSelected(page, 2)
  await expect(selectionBar(page)).toContainText(t('bulk.changed_one', { count: 1 }))
  await expect(selectionBar(page)).toContainText(t('bulk.unchanged_one', { count: 1 }))
  const tagsOf = async (uuid: string) => (await entryOf(page, uuid)).tag_details.map(({ uuid }: { uuid: string }) => uuid)
  expect(await tagsOf(made.drill)).toEqual([metal])
  expect(await tagsOf(made.saw)).toEqual([metal])
})

test('entries that the server refuses can leave the selection', async ({ page }) => {
  const made = await makeShed()
  await page.goto(`/app/areas/${made.shed}`)
  await button(page, 'inventory.selection.start').click()
  await heading(page, 'Drill').click()
  await heading(page, 'Saw').click()
  await runSelectionAction(page, t('bulk.move.action'))
  await choosePlace(page, `Cellar ${id}`)
  // Somebody else deletes one in the meantime.
  await call(page, 'DELETE', `/api/entries/${made.saw}/`)
  const dialog = page.getByRole('dialog')
  await dialog.locator('button[type=submit]').click()
  await expect(dialog.getByRole('alert')).toContainText(t('apiErrors.inaccessibleItems'))
  await dialog.getByRole('button', { name: t('bulk.deselect_one') }).click()
  await expect(dialog.getByRole('alert')).toHaveCount(0)
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  expect((await entryOf(page, made.drill)).parent).toBe(made.cellar)
  await fixtures.remove([made.saw])
})

test('a click with the shift key selects everything in between', async ({ page }) => {
  const made = await makeShed()
  await page.goto(`/app/areas/${made.shed}`)
  await button(page, 'inventory.selection.start').click()
  const names = await page.getByRole('checkbox').evaluateAll((boxes) => boxes.map((box) => box.getAttribute('aria-label')))
  // Over the sections of the page: articles, the shelf with its articles, boxes.
  expect(names).toHaveLength(5)
  await page.getByRole('checkbox', { name: names[0]!, exact: true }).click()
  await page.getByRole('checkbox', { name: names[3]!, exact: true }).click({ modifiers: ['Shift'] })
  await expectSelected(page, 4)
  await expect(page.getByRole('checkbox', { name: names[4]!, exact: true })).not.toBeChecked()
  // The other way round, on a card: takes them out again.
  await page.getByRole('heading', { name: names[1]!, exact: true }).click({ modifiers: ['Shift'] })
  await expectSelected(page, 1)
  expect(await page.evaluate(() => getSelection()?.toString())).toBe('')
})

test('actions say what they are not for', async ({ page }) => {
  const made = await makeShed()
  await page.goto('/app/areas')
  await button(page, 'inventory.selection.start').click()
  await heading(page, 'Shed').click()
  const problem = t('inventory.selection.notFor', { types: t('inventory.selection.types.area') })
  // Once areas can be inside areas, they can be moved too. The stock settings stay only for articles.
  if (has('src/utils/areas.ts')) {
    await expect(selectionBar(page).getByRole('button', { name: t('bulk.move.action'), exact: true })).toBeEnabled()
    const stock = await openSelectionAction(page, t('bulk.stock.title'))
    await expect(stock).toBeDisabled()
    await expect(stock).toContainText(problem)
    return
  }
  await expect(selectionBar(page).getByRole('button', { name: t('bulk.move.action'), exact: true })).toBeDisabled()
  await expect(selectionBar(page).getByText(`${t('bulk.move.action')}: ${problem}`)).toBeVisible()
  await expect(selectionBar(page).getByRole('button', { name: t('bulk.tags.action'), exact: true })).toBeEnabled()

  await page.setViewportSize({ width: 390, height: 844 })
  // The buttons of the wide window can stay for a moment.
  await expect(selectionBar(page).getByRole('button', { name: t('bulk.move.action'), exact: true })).toHaveCount(0)
  const action = await openSelectionAction(page, t('bulk.move.action'))
  await expect(action).toBeDisabled()
  await expect(action).toContainText(problem)
  expect(made.shed).toBeTruthy()
})

test.describe('category, field and stock', () => {
  test.skip(!hasText('bulk.category.title'), 'only moving and tags')

  let made: Awaited<ReturnType<typeof makeShed>>
  test.beforeEach(async ({ page }) => {
    made = await makeShed()
    await page.goto(`/app/areas/${made.shed}`)
    await button(page, 'inventory.selection.start').click()
    await heading(page, 'Drill').click()
    await heading(page, 'Saw').click()
  })
  const submit = (page: Page) => page.getByRole('dialog').locator('button[type=submit]')
  const select = (page: Page, key: string) => page.getByRole('dialog').getByRole('combobox', { name: t(key), exact: true })
  const valuesOf = async (page: Page, uuid: string) =>
    (await entryOf(page, uuid)).field_values.map(({ value }: { value: unknown }) => value)

  test('change the category', async ({ page }) => {
    const category = await fixtures.create('article-categories', { name: `Tools ${id}` })
    await runSelectionAction(page, t('bulk.category.title'))
    await expect(submit(page)).toBeDisabled()
    await select(page, 'bulk.category.label').selectOption(category)
    await expectFitsOnBoth(page)
    await submit(page).click()
    await expect(selectionBar(page)).toContainText(t('bulk.changed_other', { count: 2 }))
    expect((await entryOf(page, made.saw)).category).toBe(category)
  })

  test('set and remove a field', async ({ page }) => {
    const category = await fixtures.create('article-categories', { name: `Tools ${id}` })
    const checked = await fixtures.create('category-fields', { label: `Checked ${id}`, field_type: 'date', category: null })
    const power = await fixtures.create('category-fields', { label: `Power ${id}`, field_type: 'number', category })
    await call(page, 'PATCH', `/api/entries/${made.drill}/`, { category })

    await runSelectionAction(page, t('bulk.field.title'))
    await select(page, 'bulk.field.label').selectOption(checked)
    await submit(page).click()
    await expect(page.getByRole('dialog').getByRole('alert')).toHaveText(t('bulk.field.empty'))
    await page.getByRole('dialog').locator('input[type=date]').fill('2027-05-01')
    await expectFitsOnBoth(page)
    await submit(page).click()
    await expect(selectionBar(page)).toContainText(t('bulk.changed_other', { count: 2 }))
    expect(await valuesOf(page, made.saw)).toEqual(['2027-05-01'])

    // The saw is in no category, so it doesn't have this one. The dialog takes it out of the selection.
    await runSelectionAction(page, t('bulk.field.title'))
    await select(page, 'bulk.field.label').selectOption(power)
    await page.getByRole('dialog').locator('input[type=number]').fill('750')
    await submit(page).click()
    const alert = page.getByRole('dialog').getByRole('alert')
    await expect(alert).toContainText(t('apiErrors.entriesWithoutField'))
    await expect(alert).toContainText(`Saw ${id}`)
    await expect(alert).not.toContainText(`Drill ${id}`)
    await expectFitsOnBoth(page)
    await page.getByRole('dialog').getByRole('button', { name: t('bulk.deselect_one') }).click()
    await submit(page).click()
    await expectSelected(page, 1)
    expect(await valuesOf(page, made.drill)).toEqual(expect.arrayContaining(['2027-05-01', 750]))

    await heading(page, 'Saw').click()
    await runSelectionAction(page, t('bulk.field.title'))
    await select(page, 'bulk.field.label').selectOption(checked)
    await select(page, 'bulk.field.mode').selectOption('remove')
    await submit(page).click()
    await expect(selectionBar(page)).toContainText(t('bulk.changed_other', { count: 2 }))
    expect(await valuesOf(page, made.saw)).toEqual([])
  })

  test('stock tracking and the minimum quantity, only for articles', async ({ page }) => {
    await runSelectionAction(page, t('bulk.stock.title'))
    await expect(submit(page)).toBeDisabled()
    await select(page, 'bulk.stock.tracking').selectOption('on')
    await select(page, 'bulk.stock.minimum').selectOption('set')
    await page.getByRole('dialog').getByLabel(t('bulk.stock.new')).fill('3')
    await expectFitsOnBoth(page)
    await submit(page).click()
    await expect(page.getByRole('dialog')).toHaveCount(0)
    const saw = await entryOf(page, made.saw)
    expect([saw.stock_tracking, saw.field_values.map(({ value }: { value: unknown }) => value)]).toEqual([true, [3]])

    await heading(page, 'Crate').click()
    const action = await openSelectionAction(page, t('bulk.stock.title'))
    await expect(action).toContainText(t('inventory.selection.notFor', { types: t('inventory.selection.types.box') }))
    await expect(action).toBeDisabled()
  })

  test('take entries out of a collection', async ({ page }) => {
    await createCollection(page, `Workshop ${id}`, [`Drill ${id}`])
    await page.goto(`/app/areas/${made.shed}`)
    await button(page, 'inventory.selection.start').click()
    await heading(page, 'Drill').click()
    await heading(page, 'Saw').click()
    await runSelectionAction(page, t('collections.removeSelected.title'))
    await select(page, 'collections.addSelected.collection').selectOption({ label: `Workshop ${id}` })
    await expectFitsOnBoth(page)
    await submit(page).click()
    await expect(selectionBar(page)).toContainText(t('bulk.changed_one', { count: 1 }))
    await expect(selectionBar(page)).toContainText(t('bulk.unchanged_one', { count: 1 }))
  })
})

test.describe('delete', () => {
  test.skip(!hasText('bulk.delete.title'), 'the selection has no action for deleting')
  const submit = (page: Page) => page.getByRole('dialog').locator('button[type=submit]')

  test('boxes with or without their contents', async ({ page }) => {
    const made = await makeShed()
    await page.goto(`/app/areas/${made.shed}`)
    await button(page, 'inventory.selection.start').click()
    await heading(page, 'Crate').click()
    await heading(page, 'Drill').click()
    await runSelectionAction(page, t('actions.delete'))
    const dialog = page.getByRole('dialog')
    await expect(submit(page)).toHaveText(t('bulk.delete.submit_other', { count: 2 }))
    await dialog.getByLabel(t('bulk.delete.contents')).selectOption('delete')
    await expect(submit(page)).toHaveText(t('bulk.delete.submit_other', { count: 4 }))
    await expect(dialog).toContainText(t('bulk.delete.nested_other', { count: 2 }))
    await expectFitsOnBoth(page)

    // Somebody puts something into the box in the meantime.
    const late = await fixtures.entry(`Late ${id}`, { parent: made.crate })
    await submit(page).click()
    await expect(dialog.getByRole('alert')).toContainText(t('apiErrors.entriesChangedMeanwhile'))
    await expect(submit(page)).toHaveText(t('bulk.delete.submit_other', { count: 5 }))
    await dialog.getByLabel(t('bulk.delete.contents')).selectOption('keep')
    await expect(submit(page)).toHaveText(t('bulk.delete.submit_other', { count: 2 }))
    await submit(page).click()
    await expect(page.getByRole('dialog')).toHaveCount(0)
    await expect(selectionBar(page)).toHaveCount(0)
    await expect(heading(page, 'Crate')).toHaveCount(0)
    await expect(heading(page, 'Tin')).toBeVisible()
    await expect(heading(page, 'Late')).toBeVisible()
    expect((await entryOf(page, late)).parent).toBe(made.shed)
    await fixtures.remove([made.crate, made.drill])
  })

  test('what is lent out needs a tick', async ({ page }) => {
    test.skip(!has('modules/loans'), 'no loans')
    const made = await makeShed()
    await call(page, 'POST', '/api/loans/', { entry: made.screws, quantity: 1 })
    await page.goto(`/app/areas/${made.shed}`)
    await button(page, 'inventory.selection.start').click()
    await heading(page, 'Crate').click()
    await runSelectionAction(page, t('actions.delete'))
    const dialog = page.getByRole('dialog')
    // The box alone isn't lent out.
    await expect(submit(page)).toBeEnabled()
    await dialog.getByLabel(t('bulk.delete.contents')).selectOption('delete')
    await expect(dialog).toContainText(t('deleteInUse.lent', { names: `Screws ${id}` }))
    await expect(submit(page)).toBeDisabled()
    await expectFitsOnBoth(page)
    await dialog.getByLabel(t('bulk.delete.confirm')).check()
    await submit(page).click()
    await expect(heading(page, 'Crate')).toHaveCount(0)
    await fixtures.remove([made.crate, made.tin, made.screws])
  })
})

test.describe('on a phone', () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })

  test('a long press starts the selection', async ({ page }) => {
    const made = await makeShed()
    await page.goto(`/app/areas/${made.shed}`)
    const card = heading(page, 'Drill')
    await card.scrollIntoViewIfNeeded()
    const box = (await card.boundingBox())!
    const point = { x: box.x + 20, y: box.y + box.height / 2 }
    const touch = await page.context().newCDPSession(page)
    await touch.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [point] })
    await expect(selectionBar(page)).toBeVisible()
    await touch.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
    // Neither did the entry open nor its menu, and the end of the touch didn't take it out again.
    await expectSelected(page, 1)
    await expect(checkbox(page, 'Drill')).toBeChecked()
    await expect(page.getByRole('button', { name: t('actions.closeActions') })).toHaveCount(0)
    await expect(page).toHaveURL(new RegExp(`/app/areas/${made.shed}`))

    // Chrome sends no click for a tap right after another touch nearby, whatever the page does.
    await page.waitForTimeout(500)
    await heading(page, 'Saw').tap()
    await expectSelected(page, 2)
    await page.waitForTimeout(300)
    const action = await openSelectionAction(page, t('bulk.move.action'))
    await expectFitsOnBoth(page)
    await action.click()
    await choosePlace(page, `Cellar ${id}`)
    await page.getByRole('dialog').locator('button[type=submit]').click()
    await expect(page.getByRole('dialog')).toHaveCount(0)
    await expect(selectionBar(page)).toHaveCount(0)
    expect((await entryOf(page, made.saw)).parent).toBe(made.cellar)
  })

  test('the menu of a card stays on its button', async ({ page }) => {
    const made = await makeShed()
    await page.goto(`/app/areas/${made.shed}`)
    // Not by its role: the card around it takes its name from the button.
    await page.getByLabel(t('actions.actionsFor', { label: `Drill ${id}` }), { exact: true }).tap()
    await expect(page.getByRole('button', { name: t('actions.rename'), exact: true })).toBeVisible()
    await expect(selectionBar(page)).toHaveCount(0)
  })
})
