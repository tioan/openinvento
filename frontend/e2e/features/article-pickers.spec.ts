import { expect, test, type Locator, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { expectFitsOnPhone, look } from './helpers.ts'

test.skip(!has('src/components/inventory/shared/searchable-option-picker.tsx'), 'no pickers with a search')

const field = (key: string) => t(`areas.detail.fields.${key}`)
const picker = (page: Page, key: string) => page.locator('#article-create-form').getByRole('button', { name: field(key), exact: true })
const choices = (page: Page) => page.getByRole('dialog')
const addToShelf = (section: Locator) => section.getByRole('button', { name: t('areas.detail.addArticleToShelf'), exact: true })

/** Open the list, search in it and take what was found. */
async function pick(page: Page, key: string, search: string, name = search) {
  await picker(page, key).click()
  await choices(page).getByRole('textbox').fill(search)
  await choices(page).getByRole('button', { name, exact: true }).click()
  await expect(choices(page)).toHaveCount(0)
  await expect(picker(page, key)).toHaveText(name)
}

async function openGarage(page: Page) {
  await page.goto('/app/areas')
  await page.getByRole('heading', { name: 'Garage', exact: true }).click()
  await expect(page).toHaveURL(/\/app\/areas\/[0-9a-f-]+$/)
}

async function add(page: Page, kind: 'shelf' | 'box', name: string, shelf?: string) {
  await page.getByRole('main').getByRole('button', { name: t(`areas.detail.actions.${kind}`), exact: true }).click()
  await page.locator('input[name=name]').fill(name)
  if (shelf) await page.getByRole('dialog').locator('select[name=shelf]').selectOption({ label: shelf })
  await page.getByRole('dialog').locator('button[type=submit]').click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
}

test('add an article to a shelf from the page of its area', async ({ page }) => {
  const id = Date.now()
  const [shelf, article] = [`Rack ${id}`, `Clamp ${id}`]
  await openGarage(page)
  await add(page, 'shelf', shelf)
  const section = page.locator('div.rounded-2xl', { has: page.getByRole('button', { name: t('shelves.open', { name: shelf }), exact: true }) }).last()

  // The button fits into every view of the area.
  for (const view of ['grid', 'list', 'gallery', 'compact']) {
    await page.evaluate((mode) => localStorage.setItem('openinvento:inventory-view-mode', mode), view)
    await page.reload()
    await expect(addToShelf(section)).toBeVisible()
    await look(page, `add-to-shelf-${view}`)
    await expectFitsOnPhone(page)
  }
  await page.evaluate(() => localStorage.removeItem('openinvento:inventory-view-mode'))
  await page.reload()

  await addToShelf(section).click()
  await expect(page).toHaveURL(/\/articles\/new\?shelf=[0-9a-f-]+$/)
  await expect(picker(page, 'shelf')).toHaveText(shelf)
  await page.locator('input[name=name]').fill(article)
  await page.locator('button[form=article-create-form]').click()
  await expect(section.getByRole('heading', { name: article, exact: true })).toBeVisible()
})

test('search for the category, shelf and box of a new article', async ({ page }) => {
  test.setTimeout(60_000)
  const id = Date.now()
  const [shelf, box, article] = [`Wall ${id}`, `Crate ${id}`, `Plane ${id}`]
  await openGarage(page)
  await add(page, 'shelf', shelf)
  // An article has one place: the shelf of a box is also the shelf of what is in it.
  await add(page, 'box', box, shelf)
  await page.setViewportSize({ width: 390, height: 844 })
  const quickActions = page.locator('[data-floating-create-button]:visible > button')
  // The button of the desktop goes away a moment after the width has changed.
  await expect(quickActions).toHaveCount(1)
  await quickActions.click()
  await page.locator('[data-floating-create-button]:visible a[href$="/articles/new"]').click()
  await page.locator('input[name=name]').fill(article)

  await picker(page, 'category').click()
  await look(page, 'picker-category')
  const search = choices(page).getByRole('textbox')
  await search.fill('zzz')
  await expect(choices(page).getByText(t('articles.page.noCategoriesFound'))).toBeVisible()
  // Enter in the search must not save the article.
  await search.press('Enter')
  await expect(page).toHaveURL(/articles\/new$/)
  await page.keyboard.press('Escape')
  await expect(choices(page)).toHaveCount(0)

  await pick(page, 'category', t('inventory.categories.food'))
  await pick(page, 'shelf', String(id), shelf)
  await pick(page, 'box', String(id), box)
  // The choice can be taken back.
  await pick(page, 'shelf', t('areas.detail.notOnShelf'))
  await pick(page, 'shelf', String(id), shelf)
  await expectFitsOnPhone(page)
  await page.locator('button[form=article-create-form]').click()
  await expect(page).not.toHaveURL(/articles\/new/)

  await page.goto('/app/search')
  await page.locator('main form input').fill(article)
  await page.locator('main form button[type=submit]').click()
  await page.getByRole('heading', { name: article, exact: true }).click()
  await expect(page.locator('select[name=box] option:checked')).toHaveText(box)
  await expect(page.locator('select[name=shelf] option:checked')).toHaveText(shelf)
  await expect(page.locator('select[name=category] option:checked')).toHaveText(t('inventory.categories.food'))
})
