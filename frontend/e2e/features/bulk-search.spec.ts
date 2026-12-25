import { readFileSync } from 'node:fs'
import { expect, test, type Page } from '@playwright/test'
import { hasText, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { button, expectFitsOnBoth, openSelectionAction, runSelectionAction, selectionBar } from './helpers.ts'
import { openAsMember } from './members.ts'

test.skip(!hasText('inventory.selection.allFound'), 'the results of a search can not be selected')

let fixtures: Fixtures
let id: string
test.beforeEach(async ({ page }) => {
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  fixtures = new Fixtures(page, (await selectedInventory(page)).uuid)
  id = String(Date.now())
})
test.afterEach(() => fixtures.remove())

const start = (page: Page) => button(page, 'inventory.selection.start').click()
const expectSelected = (page: Page, number: number) =>
  expect(selectionBar(page).getByRole('status')).toHaveText(t(`inventory.selection.count_${number === 1 ? 'one' : 'other'}`, { count: number }))
const allFound = (page: Page, count: number) =>
  selectionBar(page).getByRole('button', { name: t('inventory.selection.allFound', { count }), exact: true })

async function csvOf(page: Page) {
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('dialog').locator('button[type=submit]').click(),
  ])
  expect(download.suggestedFilename()).toMatch(/^entries-\d{4}-\d\d-\d\d\.csv$/)
  return readFileSync(await download.path(), 'utf-8').replace('\uFEFF', '').trim().split('\r\n')
}

test('select all results, also those that are not loaded yet', async ({ page }) => {
  await fixtures.create('tags', { name: `Blue ${id}`, color: '#3366ff' })
  for (let number = 10; number < 40; number++) await fixtures.entry(`Nut ${number} ${id}`)
  await fixtures.entry(`Nut area ${id}`, { type: 'area' })
  await page.goto(`/app/search?q=nut+${id}`)
  await start(page)
  await selectionBar(page).getByRole('button', { name: t('inventory.selection.all'), exact: true }).click()
  await expectSelected(page, 24)
  await allFound(page, 31).click()
  await expectSelected(page, 31)
  await expect(allFound(page, 31)).toHaveCount(0)
  await expectFitsOnBoth(page)

  await runSelectionAction(page, t('bulk.tags.action'))
  await page.getByRole('dialog').getByRole('button', { name: t('bulk.tags.add', { name: `Blue ${id}` }) }).click()
  await page.getByRole('dialog').locator('button[type=submit]').click()
  await expect(selectionBar(page)).toContainText(t('bulk.changed_other', { count: 31 }))
  await expectSelected(page, 31)
  const tagged = await call(page, 'GET', `/api/search/?inventory=${fixtures.inventory}&tag=${encodeURIComponent(`blue ${id}`)}&limit=1`)
  expect(tagged.count).toBe(31)
})

test('select rows of the table, and export only them', async ({ page }) => {
  const shed = await fixtures.entry(`Shed ${id}`, { type: 'area' })
  for (const name of ['Axe', 'Bolt', 'Clamp', 'Drill']) await fixtures.entry(`${name} ${id}`, { parent: shed })
  await page.goto(`/app/search?q=${id}&view=table&sort=name`)
  await start(page)
  const row = (name: string) => page.getByRole('row').filter({ hasText: `${name} ${id}` })
  await row('Axe').getByRole('checkbox').click()
  await row('Clamp').getByRole('cell').last().click({ modifiers: ['Shift'] })
  await expectSelected(page, 3)
  await row('Bolt').getByRole('rowheader').click()
  await expectSelected(page, 2)
  await expect(page).toHaveURL(/\/app\/search/)
  await expectFitsOnBoth(page)

  await runSelectionAction(page, t('bulk.export.action'))
  const dialog = page.getByRole('dialog')
  // Further down there can be a field of the same name.
  for (const column of ['category', 'tags', 'quantity']) await dialog.getByRole('checkbox', { name: t(`search.table.columns.${column}`), exact: true }).first().uncheck()
  await expectFitsOnBoth(page)
  expect(await csvOf(page)).toEqual(['name,type,location', `Axe ${id},article,Shed ${id}`, `Clamp ${id},article,Shed ${id}`])
  // Nothing has changed, and the table still has its own columns.
  await expect(dialog).toHaveCount(0)
  await expectSelected(page, 2)
  await expect(page.getByRole('columnheader', { name: t('search.table.columns.tags') })).toBeVisible()
})

test('what an action changed no longer matches', async ({ page }) => {
  const old = await fixtures.create('tags', { name: `Old ${id}`, color: '#993333' })
  await fixtures.entry(`Saw ${id}`, { tags: [old] })
  await fixtures.entry(`File ${id}`, { tags: [old] })
  await page.goto(`/app/search?q=${id}&tag=${encodeURIComponent(`Old ${id}`.toLowerCase())}`)
  await start(page)
  await page.getByRole('heading', { name: `Saw ${id}`, exact: true }).click()
  await runSelectionAction(page, t('bulk.tags.action'))
  await page.getByRole('dialog').getByRole('button', { name: t('bulk.tags.remove', { name: `Old ${id}` }) }).click()
  await page.getByRole('dialog').locator('button[type=submit]').click()
  await expect(page.getByRole('heading', { name: `Saw ${id}`, exact: true })).toHaveCount(0)
  await expectSelected(page, 0)
  await expect(page.getByRole('heading', { name: `File ${id}`, exact: true })).toBeVisible()
})

test('print the labels of the selected entries', async ({ page }) => {
  for (const name of ['Saw', 'File', 'Rasp']) await fixtures.entry(`${name} ${id}`)
  await page.goto(`/app/search?q=${id}`)
  await start(page)
  await page.getByRole('heading', { name: `Saw ${id}`, exact: true }).click()
  await page.getByRole('heading', { name: `Rasp ${id}`, exact: true }).click()
  await runSelectionAction(page, t('bulk.labels.action'))
  await expect(page).toHaveURL(/\/app\/codemanagement$/)
  await expect(page.getByRole('checkbox', { name: `Saw ${id}` })).toBeChecked()
  await expect(page.getByRole('checkbox', { name: `Rasp ${id}` })).toBeChecked()
  await expect(page.getByRole('checkbox', { name: `File ${id}` })).not.toBeChecked()
  await page.goBack()
  await expect(page.getByRole('heading', { name: `Saw ${id}`, exact: true })).toBeVisible()
})

test('only in the open inventory', async ({ page }) => {
  await fixtures.entry(`Saw ${id}`)
  const other = await call(page, 'POST', '/api/inventories/', { name: `Cellar ${id}` })
  const cellar = new Fixtures(page, other.uuid)
  await cellar.entry(`Jar ${id}`)
  try {
    await page.goto(`/app/search?q=${id}&inventory=all`)
    await expect(page.getByText(t('search.selection.all'))).toBeVisible()
    await expect(button(page, 'inventory.selection.start')).toHaveCount(0)

    await page.goto(`/app/search?q=${id}&inventory=${other.uuid}`)
    await expect(page.getByText(t('search.selection.other'))).toBeVisible()
    await expectFitsOnBoth(page)
    await button(page, 'search.selection.open', { name: `Cellar ${id}` }).click()
    await start(page)
    await page.getByRole('heading', { name: `Jar ${id}`, exact: true }).click()
    await expectSelected(page, 1)
  } finally {
    await page.evaluate((home) => {
      for (const [key, value] of Object.entries(localStorage)) if (/^[0-9a-f-]{36}$/.test(value)) localStorage.setItem(key, home)
    }, fixtures.inventory)
    await cellar.remove()
    // Other tests take the first inventory of the list.
    await call(page, 'DELETE', `/api/inventories/${other.uuid}/?include_busy=true`)
  }
})

test('a viewer can export, and nothing else', async ({ page, browser }) => {
  await fixtures.entry(`Saw ${id}`)
  const viewer = await openAsMember(browser, page, `viewer-${id}`, 'viewer')
  await viewer.goto(`/app/search?q=${id}`)
  await start(viewer)
  await viewer.getByRole('heading', { name: `Saw ${id}`, exact: true }).click()
  const action = await openSelectionAction(viewer, t('bulk.export.action'))
  await expect(viewer.getByRole('dialog').getByRole('button')).toHaveText([t('bulk.export.action'), t('collected.scanMore'), /./])
  await action.click()
  expect((await csvOf(viewer))[1]).toContain(`Saw ${id}`)
  await viewer.context().close()
})
