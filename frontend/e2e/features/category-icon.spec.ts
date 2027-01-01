import { expect, test, type Page } from '@playwright/test'
import { has, hasText, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { button, expectFitsOnPhone, look } from './helpers.ts'

test.skip(!has('src/routes/inventory/manage-categories-and-fields-page.tsx') || !hasText('categoriesAndFields.iconHint'), 'categories have no icon')

let fixtures: Fixtures

test.beforeEach(async ({ page }) => {
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  fixtures = new Fixtures(page, (await selectedInventory(page)).uuid)
})

test.afterEach(() => fixtures.remove())

const dialog = (page: Page) => page.getByRole('dialog')
const iconPicker = (page: Page, form = '[role=dialog]') =>
  page.locator(`${form} button[aria-expanded]`).filter({ hasText: new RegExp(`${t('articleIconPicker.choose')}|${t('articleIconPicker.hide')}`) })

/** Pick an icon in the open form. */
async function pickIcon(page: Page, name: string, form?: string) {
  await iconPicker(page, form).click()
  const search = page.getByRole('textbox', { name: t('articleIconPicker.search') })
  await search.fill(name)
  // Enter in the search must not send the form around it.
  await search.press('Enter')
  await expect(search).toBeVisible()
  await page.getByRole('button', { name, exact: true }).click()
  await expect(iconPicker(page, form)).toContainText(name)
}

async function pickCategory(page: Page, name: string) {
  await page.locator('#article-create-form').getByRole('button', { name: t('areas.detail.fields.category'), exact: true }).click()
  await dialog(page).getByRole('textbox').fill(name)
  await dialog(page).getByRole('button', { name, exact: true }).click()
  await expect(dialog(page)).toHaveCount(0)
}

test('a category gets a default icon and loses it again', async ({ page }) => {
  const name = `Icon category ${Date.now()}`
  const uuid = await fixtures.create('article-categories', { name })
  const storedIcon = async () => (await call(page, 'GET', `/api/article-categories/${uuid}/`)).icon
  const card = page.locator('article').filter({ has: page.getByRole('heading', { name, exact: true }) })
  await page.goto('/app/manage-categories-and-fields')
  await expect(card.locator('svg.lucide-folder-kanban')).toBeVisible()

  await card.getByRole('button', { name: t('categoriesAndFields.edit'), exact: true }).first().click()
  await expect(iconPicker(page)).toContainText(t('categoriesAndFields.iconNone'))
  await pickIcon(page, 'Hammer')
  await look(page, 'category-icon')
  await expectFitsOnPhone(page)
  await dialog(page).locator('button[type=submit]').click()
  await expect(dialog(page)).toHaveCount(0)
  await expect(card.locator('svg.lucide-hammer')).toBeVisible()
  expect(await storedIcon()).toBe('Hammer')

  await card.getByRole('button', { name: t('categoriesAndFields.edit'), exact: true }).first().click()
  await expect(iconPicker(page)).toContainText('Hammer')
  await button(page, 'categoriesAndFields.iconRemove').click()
  await dialog(page).locator('button[type=submit]').click()
  await expect(card.locator('svg.lucide-folder-kanban')).toBeVisible()
  expect(await storedIcon()).toBe('')
})

test('a new article starts with the icon of its category', async ({ page }) => {
  const id = Date.now()
  const area = await fixtures.entry(`Icon area ${id}`, { type: 'area' })
  const [tools, plants, plain] = [`Tools ${id}`, `Plants ${id}`, `Plain ${id}`]
  await fixtures.create('article-categories', { name: tools, icon: 'Hammer' })
  await fixtures.create('article-categories', { name: plants, icon: 'Leaf' })
  await fixtures.create('article-categories', { name: plain })
  const form = '#article-create-form'
  const shown = iconPicker(page, form)

  await page.goto(`/app/areas/${area}/articles/new`)
  await expect(shown).toContainText('Package')
  await pickCategory(page, tools)
  await expect(shown).toContainText('Hammer')
  await pickCategory(page, plain)
  await expect(shown).toContainText('Package')
  await pickCategory(page, plants)
  await expect(shown).toContainText('Leaf')
  // An icon picked by hand stays, whatever the category is.
  await pickIcon(page, 'Wrench', form)
  await pickCategory(page, tools)
  await expect(shown).toContainText('Wrench')
  await expectFitsOnPhone(page)

  // The next article follows the category again.
  await page.goto(`/app/areas/${area}/articles/new`)
  await page.locator('input[name=name]').fill(`Claw hammer ${id}`)
  await pickCategory(page, tools)
  await expect(shown).toContainText('Hammer')
  await page.locator(`button[form=${form.slice(1)}]`).click()
  await expect(page).toHaveURL(new RegExp(`/app/areas/${area}$`))
  const answer = await call(page, 'GET', `/api/entries/?inventory=${fixtures.inventory}&type=article&parent=${area}`)
  const [stored] = (answer.results ?? answer).filter((entry: { name: string }) => entry.name === `Claw hammer ${id}`)
  expect(stored.icon).toBe('Hammer')
})
