// Bugs that the suite found and that are not fixed yet. A test here starts to fail once its bug is fixed.
import { expect, test } from '@playwright/test'
import { has, locale, t } from '../support.ts'
import { button, expectNoSidewaysScrolling } from './helpers.ts'

test.use({ viewport: { width: 390, height: 844 } })

test('the page of an article with an image fits on a phone', async ({ page }) => {
  test.fail(true, 'the image field with "Replace" and "Remove" widens the page')
  await page.goto('/app/search')
  await page.locator('main form input').fill('Cordless drill')
  await page.locator('main form button[type=submit]').click()
  await page.getByRole('heading', { name: 'Cordless drill', exact: true }).click()
  await expect(page.locator('input[name=name]')).toHaveValue('Cordless drill')
  await expectNoSidewaysScrolling(page)
})

test('a new article can be saved while the inventory is still loading', async ({ page }) => {
  test.fail(true, 'Save is enabled too early and asks to select an inventory')
  // An earlier visit has stored the selected inventory.
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  await page.route('**/api/sidebar/', async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 2000))
    await route.continue()
  })
  await page.goto('/app/articles/new')
  await page.locator('input[name=name]').fill('Saved early')
  await page.locator('button[form=article-create-form]').click()
  await expect(page).toHaveURL(/\/app\/areas$/)
})

test('the checklists show the categories in the language of the app', async ({ page }) => {
  test.skip(!has('modules/loans/ChecklistsPage.tsx'), 'no checklists')
  test.skip(locale.startsWith('en'), 'the difference is clearest in another language')
  test.fail(true, 'the page shows the stored names of the default categories, for example "food"')
  await page.goto('/app/loans/checklists')
  await button(page, 'loans.checklists.new').first().click()
  await button(page, 'loans.checklists.place.category').click()
  await page.getByRole('combobox', { name: t('loans.checklists.place.category') }).click()
  await expect(page.getByRole('option').first()).toBeVisible()
  await expect(page.getByRole('option', { name: t('inventory.categories.food'), exact: true })).toBeVisible({ timeout: 2000 })
})
