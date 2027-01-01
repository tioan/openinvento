import { expect, test, type Page } from '@playwright/test'
import { day, has, hasText, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { button, look } from './helpers.ts'
import { openAsMember } from './members.ts'

test.skip(!has('src/components/MobileTabBar.tsx'), 'This checkout has no tab bar')
test.use({ viewport: { width: 390, height: 844 } })

const tabBar = (page: Page) => page.getByRole('navigation', { name: t('sidebar.title'), exact: true })
const tab = (page: Page, key: string) => tabBar(page).getByRole('link', { name: t(key), exact: true })
const createButton = (page: Page) => page.locator('[data-floating-create-button]:visible')
const saveButton = (page: Page) => page.locator('button[form=article-details-form]')

let fixtures: Fixtures

test.beforeEach(async ({ page }) => {
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  fixtures = new Fixtures(page, (await selectedInventory(page)).uuid)
})

test.afterEach(() => fixtures.remove())

test('the tab bar leads to the main pages, and a desktop has none', async ({ page }) => {
  await expect(tab(page, 'sidebar.areas')).toHaveAttribute('aria-current', 'page')
  for (const [key, address] of [['sidebar.search', '/app/search'], ['sidebar.codeManagement', '/app/codemanagement'], ['sidebar.home', '/app/dashboard']]) {
    await tab(page, key).click()
    await expect(page).toHaveURL(new RegExp(`${address}$`))
    await expect(tab(page, key)).toHaveAttribute('aria-current', 'page')
  }
  await page.setViewportSize({ width: 1280, height: 720 })
  await expect(tabBar(page)).toHaveCount(0)
})

test('areas, shelves and boxes have one create button, and it knows the place', async ({ page }) => {
  const id = String(Date.now())
  const area = await fixtures.entry(`Shed ${id}`, { type: 'area' })
  const shelf = await fixtures.entry(`Shelf ${id}`, { type: 'shelf', parent: area })
  const box = await fixtures.entry(`Box ${id}`, { type: 'box', parent: shelf })
  for (const [address, query] of [[`areas/${area}`, ''], [`shelves/${shelf}`, `?shelf=${shelf}`], [`boxes/${box}`, `?box=${box}`]]) {
    if (address.startsWith('shelves') && !has('src/routes/inventory/shelf-page.tsx')) continue
    await page.goto(`/app/${address}`)
    await expect(page.getByRole('main').getByText(id).first()).toBeVisible()
    await expect(createButton(page)).toHaveCount(1)
    await expect(tab(page, 'sidebar.areas')).toHaveAttribute('aria-current', 'page')
    await createButton(page).locator('> button').click()
    await expect(createButton(page).locator('a[href*="/articles/new"]')).toHaveAttribute('href', `/app/areas/${area}/articles/new${query}`)
    await page.keyboard.press('Escape')
  }
})

test('the bar to save takes the place of the tab bar', async ({ page }) => {
  test.skip(!has('src/components/inventory/shared/save-bar.tsx'), 'This checkout has no save bar')
  const article = await fixtures.entry(`Mallet ${Date.now()}`)
  await page.goto(`/app/articles/${article}`)
  await expect(saveButton(page)).toBeVisible()
  await expect(tabBar(page)).toHaveCount(0)
  await saveButton(page).click({ trial: true })
  await page.waitForLoadState('networkidle')
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight))
  // No gap is left below the bar for the tab bar.
  const { y, height } = (await page.locator('[data-save-bar]').boundingBox())!
  expect(Math.round(y + height)).toBe(844)
  await look(page, 'tab-bar-article')
  await page.goBack()
  await expect(tabBar(page)).toBeVisible()
})

test('the bar for selected entries takes the place of the tab bar', async ({ page }) => {
  test.skip(!hasText('inventory.selection.start'), 'This checkout has no selection')
  const id = String(Date.now())
  const area = await fixtures.entry(`Shed ${id}`, { type: 'area' })
  await fixtures.entry(`Mallet ${id}`, { parent: area })
  await page.goto(`/app/areas/${area}`)
  await look(page, 'tab-bar-area')
  await button(page, 'inventory.selection.start').click()
  await expect(tabBar(page)).toHaveCount(0)
  await expect(createButton(page)).toHaveCount(0)
  await button(page, 'inventory.selection.stop').click()
  await expect(tabBar(page)).toBeVisible()
  await expect(createButton(page)).toHaveCount(1)
})

test('the bar for selected loans takes the place of the tab bar', async ({ page }) => {
  test.skip(!hasText('loans.selection.returnSelected'), 'This checkout has no selection of loans')
  const name = `Mallet ${Date.now()}`
  // A single loan has no box to select it.
  for (const label of [name, `Spare ${name}`]) {
    await call(page, 'POST', '/api/loans/', { entry: await fixtures.entry(label), borrower_name: 'Kim', due_at: day(5) })
  }
  await page.goto('/app/loans')
  const select = page.getByRole('checkbox', { name: t('loans.selection.select', { name }), exact: true })
  await select.check()
  await expect(tabBar(page)).toHaveCount(0)
  await button(page, 'loans.selection.returnSelected').click({ trial: true })
  await select.uncheck()
  await expect(tabBar(page)).toBeVisible()
})

test('a Viewer has the tab bar on an article too, without the create button', async ({ page, browser }) => {
  test.skip(!hasText('roles.viewer.name') && !has('src/hooks/use-can.ts'), 'This checkout has no roles')
  const article = await fixtures.entry(`Mallet ${Date.now()}`)
  const viewer = await openAsMember(browser, page, `tab-viewer-${Date.now()}`, 'viewer')
  await viewer.goto(`/app/articles/${article}`)
  await expect(viewer.getByRole('main').getByText('Mallet').first()).toBeVisible()
  await expect(tabBar(viewer)).toBeVisible()
  await expect(createButton(viewer)).toHaveCount(0)
  await viewer.context().close()
})
