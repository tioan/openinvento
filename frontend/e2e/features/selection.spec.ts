import { expect, test } from '@playwright/test'
import { has, hasText, t } from '../support.ts'
import { Fixtures, selectedInventory } from './api.ts'
import { button, createCollection, expectFitsOnBoth, runSelectionAction, selectionBar as toolbar } from './helpers.ts'

test.skip(!has('src/components/inventory/shared/EntrySelection.tsx'), 'the lists have no selection')

let fixtures: Fixtures
test.beforeEach(async ({ page }) => {
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  fixtures = new Fixtures(page, (await selectedInventory(page)).uuid)
})
test.afterEach(() => fixtures.remove())

const count = (number: number) => t('inventory.selection.count_other', { count: number })

test('lists have no selection without a module with an action', async ({ page }) => {
  test.skip(hasText('collections.addSelected.title') || hasText('bulk.move.action'), 'there is an action')
  await page.getByRole('heading', { name: 'Garage', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Bicycle pump', exact: true })).toBeVisible()
  await expect(button(page, 'inventory.selection.start')).toHaveCount(0)
})

test('add the selected entries of an area to a collection', async ({ page }) => {
  test.skip(!hasText('collections.addSelected.title'), 'collections have no action')
  const id = String(Date.now())
  const area = await fixtures.entry(`Shed ${id}`, { type: 'area' })
  const shelf = await fixtures.entry(`Shelf ${id}`, { type: 'shelf', parent: area })
  const box = await fixtures.entry(`Box ${id}`, { type: 'box', parent: shelf })
  await fixtures.entry(`Drill in the box ${id}`, { parent: box })
  await fixtures.entry(`Drill ${id}`, { parent: area })
  await fixtures.entry(`Drill bits ${id}`, { parent: shelf })
  for (let number = 1; number <= 8; number++) await fixtures.entry(`Screw ${number} ${id}`, { parent: area })
  await createCollection(page, `Workshop ${id}`, [])

  await page.goto(`/app/areas/${area}`)
  await button(page, 'inventory.selection.start').click()
  await expect(toolbar(page).getByRole('status')).toHaveText(count(0))
  // Shelves have one too since OpenInvento itself has actions.
  const shelves = hasText('bulk.move.action') ? 1 : 0
  await expect(page.getByRole('checkbox')).toHaveCount(11 + shelves)

  // With a filter, "Select all" leaves out the box, which is only shown as the place of a match.
  await page.getByRole('searchbox').fill('drill')
  await expect(page.getByRole('checkbox')).toHaveCount(3 + shelves)
  await toolbar(page).getByRole('button', { name: t('inventory.selection.all') }).click()
  await expect(toolbar(page).getByRole('status')).toHaveText(count(2))
  const boxCheckbox = page.getByRole('checkbox', { name: `Box ${id}` })
  await expect(boxCheckbox).not.toBeChecked()
  await expectFitsOnBoth(page)
  // On a phone, nothing covers the buttons. A trial click checks that without clicking.
  await page.setViewportSize({ width: 390, height: 844 })
  const actions = t(hasText('inventory.selection.actions') ? 'inventory.selection.actions' : 'collections.addSelected.title')
  for (const name of [actions, t('inventory.selection.stop')]) {
    await toolbar(page).getByRole('button', { name }).click({ trial: true })
  }
  await page.setViewportSize({ width: 1280, height: 720 })

  // It can still be selected by hand. The whole card takes the click and doesn't open the page.
  await page.getByRole('heading', { name: `Box ${id}` }).click()
  await expect(boxCheckbox).toBeChecked()
  await expect(toolbar(page).getByRole('status')).toHaveText(count(3))
  await boxCheckbox.click()
  await expect(toolbar(page).getByRole('status')).toHaveText(count(2))

  // What a filter hides isn't selected any more for the action.
  await page.getByRole('searchbox').fill('screw')
  await expect(toolbar(page).getByRole('status')).toHaveText(count(0))
  await page.getByRole('searchbox').fill('drill')
  await expect(toolbar(page).getByRole('status')).toHaveText(count(2))

  await runSelectionAction(page, t('collections.addSelected.title'))
  const dialog = page.getByRole('dialog')
  await dialog.locator('select').selectOption({ label: `Workshop ${id}` })
  await expectFitsOnBoth(page)
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  await expect(toolbar(page)).toHaveCount(0)
  await expect(page.getByRole('checkbox')).toHaveCount(0)

  await page.goto('/app/collections')
  await page.getByRole('link', { name: `Workshop ${id}` }).first().click()
  const links = page.getByRole('main').getByRole('link', { name: new RegExp(`Drill.*${id}`) })
  await expect(links).toHaveCount(2)
  await expect(page.getByRole('link', { name: `Box ${id}` })).toHaveCount(0)
})

test('select entries in the gallery', async ({ page }) => {
  test.skip(!hasText('collections.addSelected.title') || !hasText('inventory.view.gallery'), 'there is no gallery or no action')
  const id = String(Date.now())
  const area = await fixtures.entry(`Shed ${id}`, { type: 'area' })
  const box = await fixtures.entry(`Box ${id}`, { type: 'box', parent: area })
  await fixtures.entry(`Drill ${id}`, { parent: box })
  await fixtures.entry(`Saw ${id}`, { parent: box })

  await page.goto(`/app/boxes/${box}`)
  await button(page, 'inventory.view.gallery').first().click()
  await button(page, 'inventory.selection.start').click()
  const drill = page.getByRole('checkbox', { name: `Drill ${id}` })
  // The page of a box also has the checkboxes of its collections.
  await expect(page.getByRole('checkbox', { name: id })).toHaveCount(2)
  // A click on the card selects it, also with the shift key, which shows the photos otherwise.
  await page.getByRole('heading', { name: `Drill ${id}` }).click()
  await expect(drill).toBeChecked()
  await page.getByRole('heading', { name: `Saw ${id}` }).click({ modifiers: ['Shift'] })
  await expect(toolbar(page).getByRole('status')).toHaveText(count(2))
  await drill.click()
  await expect(drill).not.toBeChecked()
  await expect(page).toHaveURL(new RegExp(`/app/boxes/${box}`))
  await expectFitsOnBoth(page)

  await toolbar(page).getByRole('button', { name: t('inventory.selection.stop') }).click()
  await page.getByRole('heading', { name: `Drill ${id}` }).click()
  await expect(page).toHaveURL(/\/app\/articles\//)
})
