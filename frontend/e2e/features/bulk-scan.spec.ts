import { expect, test, type Page } from '@playwright/test'
import { has, hasText, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { show, useDrawnCamera } from './camera.ts'
import { answerIfAsked, button, expectAsked, expectFitsOnBoth, look, runSelectionAction, selectionBar } from './helpers.ts'

test.skip(!has('src/routes/inventory/collected-entries-page.tsx'), 'nothing can be collected by scanning')

let fixtures: Fixtures
let id: string
test.beforeEach(async ({ page }) => {
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  fixtures = new Fixtures(page, (await selectedInventory(page)).uuid)
  id = String(Date.now())
})
test.afterEach(() => fixtures.remove())

const entryOf = async (page: Page, uuid: string) => (await call(page, 'GET', `/api/entries/?ids=${uuid}`))[0]
const field = (page: Page) => page.getByRole('textbox', { name: t('collected.code'), exact: true })
// The path at the top of the page has list items too, but no buttons.
const rows = (page: Page) => page.getByRole('main').getByRole('listitem').filter({ has: page.getByRole('button') })
const notice = (page: Page) => page.getByRole('main').getByRole('status').first()
const checkbox = (page: Page, name: string) => page.getByRole('checkbox', { name: `${name} ${id}`, exact: true })
const expectSelected = (page: Page, number: number) =>
  expect(selectionBar(page).getByRole('status')).toHaveText(t(`inventory.selection.count_${number === 1 ? 'one' : 'other'}`, { count: number }))

/** Like a barcode scanner, which types and presses Enter. */
async function scan(page: Page, uuid: string) {
  await expect(field(page)).toBeFocused()
  await page.keyboard.type((await entryOf(page, uuid)).identifier)
  await page.keyboard.press('Enter')
}

test('scan several things and move them together', async ({ page }) => {
  const cellar = await fixtures.entry(`Cellar ${id}`, { type: 'area' })
  const saw = await fixtures.entry(`Saw ${id}`)
  const file = await fixtures.entry(`File ${id}`)
  await page.goto('/app/codemanagement')
  await expectFitsOnBoth(page)
  await page.getByRole('main').getByRole('link', { name: t('collected.open') }).or(button(page, 'collected.open')).click()
  await expect(page.getByText(t('collected.empty'))).toBeVisible()
  await scan(page, saw)
  await expect(notice(page)).toHaveText(t('collected.added', { name: `Saw ${id}` }))
  await scan(page, file)
  await expectSelected(page, 2)
  await scan(page, saw)
  await expect(notice(page)).toHaveText(t('collected.already', { name: `Saw ${id}` }))
  await expect(rows(page)).toHaveCount(2)
  await look(page, 'collected')
  await expectFitsOnBoth(page)

  // Loading the page again on a phone doesn't lose anything.
  await page.reload()
  await expectSelected(page, 2)
  await runSelectionAction(page, t('bulk.move.action'))
  await page.getByRole('dialog').getByRole('button', { name: t('bulk.move.place') }).click()
  await page.getByPlaceholder(t('bulk.move.search')).fill(`Cellar ${id}`)
  await page.getByRole('button', { name: `Cellar ${id}`, exact: true }).click()
  await page.getByRole('dialog').locator('button[type=submit]').click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(selectionBar(page)).toHaveCount(0)
  expect((await entryOf(page, saw)).parent).toBe(cellar)
  expect((await entryOf(page, file)).parent).toBe(cellar)

  // With more than one entry on the list the page asks first.
  const asked = await answerIfAsked(page, 'collected.clearQuestion.title')
  await button(page, 'collected.clear').click()
  if (hasText('collected.clearQuestion.title')) {
    await expectAsked(page, asked)
    expect(asked[0]).toContain(t('collected.clearQuestion.text', { count: 2 }))
  }
  await page.reload()
  await expect(page.getByText(t('collected.empty'))).toBeVisible()
})

test('a selection goes along, and what is deleted leaves the list', async ({ page }) => {
  const shed = await fixtures.entry(`Shed ${id}`, { type: 'area' })
  const old = await fixtures.entry(`Old ${id}`)
  const saw = await fixtures.entry(`Saw ${id}`, { parent: shed })
  const file = await fixtures.entry(`File ${id}`)
  await page.goto('/app/selection')
  await scan(page, old)
  await expect(rows(page)).toHaveCount(1)

  await page.goto(`/app/areas/${shed}`)
  await button(page, 'inventory.selection.start').click()
  await page.getByRole('heading', { name: `Saw ${id}`, exact: true }).click()
  await runSelectionAction(page, t('collected.scanMore'))
  await expect(page).toHaveURL(/\/app\/selection$/)
  await scan(page, file)
  // What was left from before is still there, but not selected.
  await expect(rows(page)).toHaveCount(3)
  await expectSelected(page, 2)
  await expect(checkbox(page, 'Old')).not.toBeChecked()

  await page.getByRole('button', { name: t('collected.remove', { name: `Old ${id}` }), exact: true }).click()
  await expect(rows(page)).toHaveCount(2)
  await runSelectionAction(page, t('actions.delete'))
  await page.getByRole('dialog').locator('button[type=submit]').click()
  await expect(page.getByText(t('collected.empty'))).toBeVisible()
  await fixtures.remove([saw, file])
})

test('codes that fit nothing here, or several entries', async ({ page }) => {
  const other = await call(page, 'POST', '/api/inventories/', { name: `Club ${id}` })
  const club = new Fixtures(page, other.uuid)
  const tent = await club.entry(`Tent ${id}`)
  const barcodes_input = [{ kind: 'other', value: `SAME-${id}` }]
  await fixtures.entry(`Red pen ${id}`, { barcodes_input })
  await fixtures.entry(`Blue pen ${id}`, { barcodes_input })
  await page.goto('/app/selection')
  await scan(page, tent)
  await expect(page.getByText(t('collected.otherInventory', { name: `Tent ${id}`, inventory: `Club ${id}` }))).toBeVisible()
  await expect(rows(page)).toHaveCount(0)

  await field(page).fill(`SAME-${id}`)
  await field(page).press('Enter')
  await page.getByRole('dialog').getByRole('button', { name: new RegExp(`Blue pen ${id}`) }).click()
  await expect(rows(page)).toHaveCount(1)
  await expect(checkbox(page, 'Blue pen')).toBeChecked()
  await club.remove()
  // Other tests take the first inventory of the list.
  await call(page, 'DELETE', `/api/inventories/${other.uuid}/?include_busy=true`)
})

test.describe('camera', () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })

  test('one label after another', async ({ page }) => {
    await useDrawnCamera(page)
    const made = []
    for (const name of ['Saw', 'File']) made.push(await entryOf(page, await fixtures.entry(`${name} ${id}`)))
    await page.goto('/app/selection')
    await button(page, 'collected.camera').click()
    for (const [index, entry] of made.entries()) {
      await show(page, entry)
      await expect(rows(page)).toHaveCount(index + 1)
      await expect(notice(page)).toHaveText(t('collected.added', { name: entry.name }))
    }
    await expectSelected(page, 2)
    await look(page, 'collected-camera')
  })
})
