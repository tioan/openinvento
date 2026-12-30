import { expect, test } from '@playwright/test'

// The areas and boxes come from backend/scripts/seed_test_data.py.
test('create an article, find it and move it to another area', async ({ page }) => {
  const name = `Head torch ${Date.now()}`

  await page.goto('/app/areas')
  await page.getByRole('heading', { name: 'Garage', exact: true }).click()
  await expect(page).toHaveURL(/\/app\/areas\/[0-9a-f-]+$/)
  const garage = new URL(page.url()).pathname
  await page.locator('[data-floating-create-button]:visible > button').click()
  await page.locator('[data-floating-create-button]:visible a[href$="/articles/new"]').click()
  await page.locator('input[name=name]').fill(name)
  await page.locator('input[name=quantity]').fill('3')
  await page.locator('button[form=article-create-form]').click()

  await expect(page).toHaveURL(new RegExp(`${garage}$`))
  await expect(page.getByRole('heading', { name, exact: true })).toBeVisible()

  await page.goto('/app/search')
  await page.locator('main form input').fill(name)
  await page.locator('main form button[type=submit]').click()
  await page.getByRole('heading', { name, exact: true }).click()
  await expect(page.locator('input[name=quantity]')).toHaveValue('3')

  await page.locator('select[name=area]').selectOption({ label: 'Kitchen' })
  await page.locator('select[name=box]').selectOption({ label: 'Pantry box' })
  await page.locator('button[form=article-details-form]').click()

  // Saving opens the box that holds the article now.
  await expect(page).toHaveURL(/\/app\/boxes\/[0-9a-f-]+$/)
  await expect(page.getByRole('heading', { name: 'Pantry box', exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name, exact: true })).toBeVisible()
  await page.goto(garage)
  await expect(page.getByRole('heading', { name: 'Cordless drill', exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name, exact: true })).toHaveCount(0)
})
