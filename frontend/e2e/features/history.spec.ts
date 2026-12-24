import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { Fixtures, call, selectedInventory } from './api.ts'
import { button, createArticle, expectFitsOnBoth, expectNoSidewaysScrolling, look } from './helpers.ts'

test.skip(!has('src/components/inventory/entry-history.tsx'), 'no history')

const trigger = (page: Page) => page.locator('[data-slot=collapsible-trigger]').filter({ has: page.getByText(t('history.title'), { exact: true }) })
const card = (page: Page) => page.locator('[data-slot=collapsible]').filter({ has: trigger(page) })
const rows = (page: Page) => card(page).getByRole('listitem')
const changed = (field: string, before: string, after: string) => t('history.changed', { field: t(`history.fields.${field}`), before, after })
const settings = (page: Page, changes: object) => call(page, 'PATCH', '/api/instance-settings/', changes)

let things: Fixtures

test.beforeEach(async ({ page }) => {
  await page.goto('/app/dashboard')
  things = new Fixtures(page, (await selectedInventory(page)).uuid)
})

test('the card of an article', async ({ page }) => {
  await createArticle(page, 'Pocket lamp', 12)
  const path = new URL(page.url()).pathname
  await expect(trigger(page)).toContainText(t('history.createdBy', { name: '', date: '' }).split(',')[0].trim())
  // The changes are behind a click.
  await expect(rows(page)).toHaveCount(0)
  await page.locator('input[name=name]').fill('Head lamp')
  await page.locator('input[name=quantity]').fill('9')
  await page.locator('button[form=article-details-form]').click()
  await expect(page).toHaveURL(/\/app\/areas\/[0-9a-f-]+$/)

  await page.goto(path)
  await trigger(page).click()
  await expect(rows(page)).toHaveCount(3)
  await expect(card(page)).toContainText(changed('quantity', '12', '9'))
  await expect(card(page)).toContainText(changed('name', 'Pocket lamp', 'Head lamp'))
  await expect(rows(page).last()).toContainText(t('history.kinds.entry_created'))
  await trigger(page).scrollIntoViewIfNeeded()
  await look(page, 'history-article')
  await expectFitsOnBoth(page)
})

test('boxes, areas and shelves have a card, and older changes come in steps', async ({ page }) => {
  const area = await things.entry('History hall', { type: 'area' })
  const other = await things.entry('History attic', { type: 'area' })
  const shelf = await things.entry('History shelf', { type: 'shelf', parent: area })
  const box = await things.entry('History box', { type: 'box', parent: area })
  await call(page, 'PATCH', `/api/entries/${box}/`, { parent: other })
  for (let step = 1; step <= 20; step += 1) await call(page, 'PATCH', `/api/entries/${box}/`, { description: `Step ${step}` })

  await page.goto(`/app/boxes/${box}`)
  await trigger(page).click()
  await expect(rows(page)).toHaveCount(20)
  await button(page, 'history.more').click()
  await expect(rows(page)).toHaveCount(22)
  await expect(button(page, 'history.more')).toHaveCount(0)
  await expect(card(page)).toContainText(t('history.moved', { before: 'History hall', after: 'History attic' }))
  await expectNoSidewaysScrolling(page)

  await page.goto(`/app/areas/${area}`)
  await trigger(page).click()
  await expect(rows(page)).toHaveText([new RegExp(t('history.kinds.entry_created'))])
  await page.goto(`/app/shelves/${shelf}`)
  await trigger(page).click()
  await expect(rows(page)).toHaveText([new RegExp(t('history.kinds.entry_created'))])
  await things.remove()
})

test('the list of the inventory has deleted entries and filters', async ({ page }) => {
  const kept = await things.entry('Kept hammer', { quantity: 2 })
  const gone = await call(page, 'POST', '/api/entries/', { inventory: things.inventory, name: 'Lost hammer', type: 'article' })
  await call(page, 'PATCH', `/api/entries/${kept}/`, { quantity: 1 })
  await call(page, 'DELETE', `/api/entries/${gone.uuid}/`)

  await page.goto('/app/inventory-settings')
  await page.getByRole('button', { name: new RegExp(t('history.menuDescription')) }).click()
  await expect(page).toHaveURL(/inventory-settings\/history$/)
  // The breadcrumb is a list too; only changes have a time.
  const list = page.getByRole('main').getByRole('listitem').filter({ has: page.locator('time') })
  await expect(list.first()).toContainText('Lost hammer')
  await expect(list.first()).toContainText(t('history.kinds.entry_deleted'))
  await expect(page.getByRole('main').getByRole('link', { name: 'Lost hammer' })).toHaveCount(0)
  await look(page, 'history-inventory')
  await expectFitsOnBoth(page)

  await page.getByRole('combobox', { name: t('history.filterKind'), exact: true }).selectOption('entry_quantity_changed')
  await expect(list.first()).toContainText('Kept hammer')
  await expect(list.first()).toContainText(changed('quantity', '2', '1'))
  await expect(page.getByRole('main').getByText(t('history.kinds.entry_deleted'), { exact: true }).and(page.locator('p'))).toHaveCount(0)
  await page.getByRole('combobox', { name: t('history.filterPerson'), exact: true }).selectOption({ index: 1 })
  await expect(list.first()).toContainText('Kept hammer')
  await page.getByRole('main').getByRole('link', { name: 'Kept hammer' }).first().click()
  await expect(page).toHaveURL(new RegExp(`/app/articles/${kept}$`))
  await things.remove()
})

test('the export asks whether to name people', async ({ page }) => {
  await page.goto('/app/inventory-settings/data')
  const names = page.getByRole('checkbox', { name: t('history.exportNames') })
  await expect(names).toBeChecked()
  for (const wanted of [true, false]) {
    await names.setChecked(wanted)
    const [request] = await Promise.all([
      page.waitForRequest(/\/export\//),
      button(page, 'settings.inventory.exportCsv').click(),
    ])
    expect(new URL(request.url()).searchParams.get('history_names')).toBe(String(wanted))
    await expect(button(page, 'settings.inventory.exportCsv')).toBeEnabled()
  }
  await expectFitsOnBoth(page)
})

test('an administrator chooses how long the history is kept', async ({ page }) => {
  await page.goto('/app/settings')
  await page.getByRole('button', { name: new RegExp(t('settings.admin.generalSettings')) }).click()
  const keep = page.getByLabel(t('settings.admin.history.keepLabel'), { exact: true })
  await expect(keep).toHaveValue('forever')
  try {
    // Refused at first: nothing changes, because the shorter time deletes something.
    page.once('dialog', (dialog) => void dialog.dismiss())
    await keep.selectOption('1_year')
    await expect(keep).toHaveValue('forever')
    page.once('dialog', (dialog) => void dialog.accept())
    await keep.selectOption('1_year')
    await expect(keep).toHaveValue('1_year')
    await expect.poll(async () => (await call(page, 'GET', '/api/instance-settings/')).entry_history).toBe('1_year')
    const names = page.getByRole('switch', { name: t('settings.admin.history.keepNames') })
    await names.click()
    await expect(names).toBeChecked()
    await expect.poll(async () => (await call(page, 'GET', '/api/instance-settings/')).history_keeps_names).toBe(true)
    await keep.scrollIntoViewIfNeeded()
    await look(page, 'history-settings')
    await expectFitsOnBoth(page)

    await settings(page, { entry_history: 'off' })
    const silent = await things.entry('Silent bell')
    await page.goto(`/app/articles/${silent}`)
    await expect(page.locator('input[name=name]')).toHaveValue('Silent bell')
    await expect(trigger(page)).toHaveCount(0)
  } finally {
    await settings(page, { entry_history: 'forever', history_keeps_names: false })
    await things.remove()
  }
})
