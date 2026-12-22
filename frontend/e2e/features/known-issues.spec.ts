// Bugs that the suite found and that are not fixed yet. A test here starts to fail once its bug is fixed.
import { expect, test } from '@playwright/test'
import { expectNoSidewaysScrolling } from './helpers.ts'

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
  await page.route('**/api/sidebar/', async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 2000))
    await route.continue()
  })
  await page.goto('/app/articles/new')
  await page.locator('input[name=name]').fill('Saved early')
  await page.locator('button[form=article-create-form]').click()
  await expect(page).toHaveURL(/\/app\/areas$/)
})
