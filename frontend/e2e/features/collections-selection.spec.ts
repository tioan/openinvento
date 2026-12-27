import { expect, test, type Locator, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { button, expectFitsOnBoth, runSelectionAction, selectionBar } from './helpers.ts'

test.skip(!has('modules/collections/CollectionEntryRow.tsx'), 'the page of a collection has no selection')

let fixtures: Fixtures
let id: string
test.beforeEach(async ({ page }) => {
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  fixtures = new Fixtures(page, (await selectedInventory(page)).uuid)
  id = String(Date.now())
})
test.afterEach(() => fixtures.remove())

const checkbox = (page: Page, name: string) => page.getByRole('checkbox', { name: `${name} ${id}`, exact: true })
const entryLink = (page: Page, name: string) => page.getByRole('main').getByRole('link', { name: `${name} ${id}` })
const removeButton = (page: Page, name: string) => button(page, 'collections.removeEntry', { name: `${name} ${id}` })
const expectSelected = (page: Page, number: number) =>
  expect(selectionBar(page).getByRole('status')).toHaveText(t(`inventory.selection.count_${number === 1 ? 'one' : 'other'}`, { count: number }))

/** A collection with three articles, added by hand. They are listed by name. */
async function makeCollection(page: Page) {
  const entries = [] as string[]
  for (const name of ['Drill', 'Saw', 'Vice']) entries.push(await fixtures.entry(`${name} ${id}`))
  const collection = await fixtures.create('collections', { name: `Workshop ${id}`, description: '' })
  await call(page, 'POST', `/api/collections/${collection}/entries/`, { entries })
  return collection
}

test('select entries of a collection and act on them', async ({ page }) => {
  const collection = await makeCollection(page)
  await page.goto(`/app/collections/${collection}`)
  await expect(entryLink(page, 'Drill')).toBeVisible()
  await expect(removeButton(page, 'Drill')).toBeVisible()
  await expect(page.getByRole('main').getByRole('checkbox', { name: new RegExp(id) })).toHaveCount(0)

  await button(page, 'inventory.selection.start').click()
  await expectSelected(page, 0)
  // While selecting, a row neither opens its entry nor has buttons of its own.
  await expect(entryLink(page, 'Drill')).toHaveCount(0)
  await expect(removeButton(page, 'Drill')).toHaveCount(0)

  // The whole row takes the click, and one with the shift key takes all rows up to it.
  await page.getByRole('main').getByText(`Drill ${id}`, { exact: true }).click()
  await expectSelected(page, 1)
  await page.getByRole('main').getByText(`Vice ${id}`, { exact: true }).click({ modifiers: ['Shift'] })
  await expectSelected(page, 3)
  await checkbox(page, 'Saw').click()
  await expectSelected(page, 2)
  // Here the bar is for taking entries out of the collection. Deleting them for good is a click further, at the end.
  const bar = selectionBar(page)
  await expect(bar.getByRole('button', { name: t('collections.removeSelected.title'), exact: true })).toBeVisible()
  await expect(bar.getByRole('button', { name: t('actions.delete'), exact: true })).toHaveCount(0)
  await bar.getByRole('button', { name: t('inventory.selection.more'), exact: true }).click()
  await expect(page.getByRole('menuitem').last()).toHaveText(t('actions.delete'))
  await page.keyboard.press('Escape')
  await expectFitsOnBoth(page)
  await expect(page).toHaveURL(new RegExp(`/app/collections/${collection}`))

  await runSelectionAction(page, t('collections.removeSelected.title'))
  const dialog = page.getByRole('dialog')
  // The collection of the page is the one to take them out of.
  await expect(dialog.locator('select')).toHaveValue(collection)
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  // The page shows the change without a reload, and the rest can still be selected.
  await expect(checkbox(page, 'Drill')).toHaveCount(0)
  await expect(checkbox(page, 'Vice')).toHaveCount(0)
  await expect(checkbox(page, 'Saw')).toBeVisible()
  await expectSelected(page, 0)

  await selectionBar(page).getByRole('button', { name: t('inventory.selection.stop') }).click()
  await expect(entryLink(page, 'Saw')).toBeVisible()
  await expect(removeButton(page, 'Saw')).toBeVisible()
})

test('a collection of another inventory has no selection', async ({ page }) => {
  const other = new Fixtures(page, (await call(page, 'POST', '/api/inventories/', { name: `Club ${id}` })).uuid)
  try {
    const article = await other.entry(`Drill ${id}`)
    const collection = await other.create('collections', { name: `Club ${id}`, description: '' })
    await call(page, 'POST', `/api/collections/${collection}/entries/`, { entries: [article] })
    // The actions would offer the places and tags of the open inventory.
    await page.goto(`/app/collections/${collection}`)
    await expect(entryLink(page, 'Drill')).toBeVisible()
    await expect(button(page, 'inventory.selection.start')).toHaveCount(0)
  } finally {
    await call(page, 'DELETE', `/api/inventories/${other.inventory}/?include_busy=true`)
  }
})

test.describe('on a phone', () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })

  /** Holds a finger on what the locator shows until the selection bar is there, and lifts it again. */
  async function longPress(page: Page, target: Locator) {
    await target.scrollIntoViewIfNeeded()
    const box = (await target.boundingBox())!
    const point = { x: box.x + 20, y: box.y + box.height / 2 }
    const touch = await page.context().newCDPSession(page)
    await touch.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [point] })
    await expect(selectionBar(page)).toBeVisible()
    await touch.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
    // A click at the end of the touch would come now.
    await page.waitForTimeout(300)
  }

  test('a long press starts the selection', async ({ page }) => {
    const collection = await makeCollection(page)
    await page.goto(`/app/collections/${collection}`)
    await longPress(page, entryLink(page, 'Drill'))
    // The entry didn't open, and only the one that was held is selected, although the list moved.
    await expectSelected(page, 1)
    await expect(checkbox(page, 'Drill')).toBeChecked()
    await expect(page).toHaveURL(new RegExp(`/app/collections/${collection}`))
    await expectFitsOnBoth(page)
  })

  test('the sheet of actions starts with taking out and ends with deleting', async ({ page }) => {
    await page.goto(`/app/collections/${await makeCollection(page)}`)
    await button(page, 'inventory.selection.start').click()
    await checkbox(page, 'Drill').click()
    await selectionBar(page).getByRole('button', { name: t('inventory.selection.actions'), exact: true }).click()
    const actions = page.getByRole('dialog').locator('[data-slot=sheet-header] + div > button')
    await expect(actions.first()).toHaveText(t('collections.removeSelected.title'))
    await expect(actions.last()).toHaveText(t('actions.delete'))
  })

  test('a long press in a compact list selects only that entry', async ({ page }) => {
    const area = await fixtures.entry(`Shed ${id}`, { type: 'area' })
    for (const name of ['Drill', 'Saw']) await fixtures.entry(`${name} ${id}`, { parent: area })
    await page.evaluate(() => localStorage.setItem('openinvento:inventory-view-mode', 'compact'))
    await page.goto(`/app/areas/${area}`)
    await longPress(page, page.getByRole('heading', { name: `Drill ${id}`, exact: true }))
    await expectSelected(page, 1)
    await expect(checkbox(page, 'Drill')).toBeChecked()
  })
})
