import { expect, test } from '@playwright/test'
import { admin } from './support.ts'

test.use({ storageState: { cookies: [], origins: [] } })

test('a page of the app needs a sign-in and opens after it', async ({ page }) => {
  await page.goto('/app/search')
  await expect(page).toHaveURL(/\/auth\/login$/)

  await page.locator('#identifier').fill(admin.username)
  await page.locator('#password').fill('wrong')
  await page.locator('button[type=submit]').click()
  await expect(page.getByRole('alert')).toBeVisible()
  await expect(page).toHaveURL(/\/auth\/login$/)

  await page.locator('#password').fill(admin.password)
  await page.locator('button[type=submit]').click()
  await expect(page).toHaveURL(/\/app\/search$/)
})
