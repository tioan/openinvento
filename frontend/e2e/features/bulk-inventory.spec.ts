import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { button, expectFitsOnBoth, openSelectionAction, runSelectionAction, selectionBar } from './helpers.ts'
import { openAsMember } from './members.ts'

test.skip(!has('src/components/bulk/InventoryDialog.tsx'), 'entries cannot move to another inventory together')

let fixtures: Fixtures
let club: Fixtures
let id: string
test.beforeEach(async ({ page }) => {
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  fixtures = new Fixtures(page, (await selectedInventory(page)).uuid)
  id = String(Date.now())
  club = new Fixtures(page, (await call(page, 'POST', '/api/inventories/', { name: `Club ${id}` })).uuid)
})
test.afterEach(async ({ page }) => {
  await fixtures.remove()
  await call(page, 'DELETE', `/api/inventories/${club.inventory}/?include_busy=true`)
})

const heading = (page: Page, name: string) => page.getByRole('heading', { name: `${name} ${id}`, exact: true })
const submit = (page: Page) => page.getByRole('dialog').locator('button[type=submit]')
const entryOf = async (page: Page, uuid: string) => (await call(page, 'GET', `/api/entries/?ids=${uuid}`))[0]

async function choosePlace(page: Page, name: string) {
  await page.getByRole('dialog').getByRole('button', { name: t('bulk.move.place') }).click()
  await page.getByPlaceholder(t('bulk.move.search')).fill(name)
  await page.getByRole('button', { name, exact: true }).click()
}

/** A shed with a saw and a crate, which has screws. The tag and the category don't exist in the club. */
async function makeShed() {
  const category = await fixtures.create('article-categories', { name: `Tools ${id}` })
  const tag = await fixtures.create('tags', { name: `Metal ${id}`, color: '#112233' })
  const shed = await fixtures.entry(`Shed ${id}`, { type: 'area' })
  const crate = await fixtures.entry(`Crate ${id}`, { type: 'box', parent: shed })
  const saw = await fixtures.entry(`Saw ${id}`, { parent: shed, category })
  const screws = await fixtures.entry(`Screws ${id}`, { parent: crate, tags: [tag] })
  return { shed, crate, saw, screws }
}

test('a box and an article go to another inventory', async ({ page }) => {
  const made = await makeShed()
  const hall = await club.entry(`Hall ${id}`, { type: 'area' })
  await page.goto(`/app/areas/${made.shed}`)
  await button(page, 'inventory.selection.start').click()
  await heading(page, 'Crate').click()
  await heading(page, 'Saw').click()
  await runSelectionAction(page, t('bulk.inventory.action'))
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel(t('bulk.inventory.label')).selectOption(club.inventory)
  await expect(dialog).toContainText(t('bulk.inventory.nested_one', { count: 1 }))
  await expect(dialog).toContainText(t('bulk.inventory.newTags', { names: `Metal ${id}` }))
  await expect(dialog).toContainText(t('bulk.inventory.lostCategory_one', { name: `Tools ${id}`, count: 1 }))
  await choosePlace(page, `Hall ${id}`)
  await expect(submit(page)).toBeDisabled()
  await dialog.getByLabel(t('bulk.inventory.confirm')).check()
  await expectFitsOnBoth(page)
  await submit(page).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(selectionBar(page)).toHaveCount(0)
  await expect(heading(page, 'Crate')).toHaveCount(0)

  const [crate, saw, screws] = [await entryOf(page, made.crate), await entryOf(page, made.saw), await entryOf(page, made.screws)]
  expect([crate.inventory, saw.inventory, screws.inventory]).toEqual([club.inventory, club.inventory, club.inventory])
  expect([crate.parent, saw.parent, screws.parent]).toEqual([hall, hall, made.crate])
  expect(saw.category).toBeNull()
  await fixtures.remove([made.crate, made.saw, made.screws])
})

test('an area and what is selected in it need no place', async ({ page }) => {
  const made = await makeShed()
  await page.goto('/app/areas')
  await button(page, 'inventory.selection.start').click()
  await heading(page, 'Shed').click()
  await runSelectionAction(page, t('bulk.inventory.action'))
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel(t('bulk.inventory.label')).selectOption(club.inventory)
  await choosePlace(page, t('bulk.move.noPlace'))
  await dialog.getByLabel(t('bulk.inventory.confirm')).check()
  await submit(page).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(heading(page, 'Shed')).toHaveCount(0)
  expect((await entryOf(page, made.screws)).inventory).toBe(club.inventory)
  await fixtures.remove(Object.values(made))
})

test('what is lent out leaves the selection and stays', async ({ page }) => {
  test.skip(!has('modules/loans'), 'no loans')
  const made = await makeShed()
  await club.entry(`Hall ${id}`, { type: 'area' })
  await call(page, 'POST', '/api/loans/', { entry: made.screws, quantity: 1 })
  await page.goto(`/app/areas/${made.shed}`)
  await button(page, 'inventory.selection.start').click()
  await heading(page, 'Crate').click()
  await heading(page, 'Saw').click()
  await runSelectionAction(page, t('bulk.inventory.action'))
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel(t('bulk.inventory.label')).selectOption(club.inventory)
  await expect(dialog.getByRole('alert')).toContainText(t('apiErrors.entryInUseCantMove'))
  await expect(dialog.getByRole('alert')).toContainText(t('deleteInUse.lent', { names: `Screws ${id}` }))
  await expect(submit(page)).toBeDisabled()
  await expectFitsOnBoth(page)
  // The screws aren't selected themselves, but the crate they are in.
  await dialog.getByRole('button', { name: t('bulk.deselect_one') }).click()
  await expect(dialog.getByRole('alert')).toHaveCount(0)
  await choosePlace(page, `Hall ${id}`)
  await dialog.getByLabel(t('bulk.inventory.confirm')).check()
  await submit(page).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(heading(page, 'Saw')).toHaveCount(0)
  await expect(heading(page, 'Crate')).toBeVisible()
  await fixtures.remove([made.saw])
})

test('without another inventory to edit, there is no such action', async ({ page, browser }) => {
  await fixtures.entry(`Saw ${id}`)
  const member = await openAsMember(browser, page, `member-${id}`, 'admin')
  // Everybody gets an inventory of their own.
  const own = (await call(member, 'GET', '/api/inventories/')).filter(({ uuid }: { uuid: string }) => uuid !== fixtures.inventory)
  for (const { uuid } of own) await call(member, 'DELETE', `/api/inventories/${uuid}/`)
  await member.goto(`/app/search?q=${id}`)
  await button(member, 'inventory.selection.start').click()
  await heading(member, 'Saw').click()
  await openSelectionAction(member, t('bulk.export.action'))
  await expect(member.getByText(t('bulk.inventory.action'), { exact: true })).toHaveCount(0)
  await member.context().close()
})
