import { expect, test } from '@playwright/test'
import { call } from './features/api.ts'
import { sessionFile } from './support.ts'

test.use({ storageState: { cookies: [], origins: [] } })

test('somebody new signs up and starts with an inventory', async ({ page, browser, baseURL }) => {
  await page.goto('/auth/login')
  await page.locator('a[href="/auth/signup"]').click()
  await page.locator('#name').fill('Sam Newcomer')
  await page.locator('#username').fill('e2e-newcomer')
  await page.locator('#password').fill('a-password-for-the-newcomer')
  await page.locator('#confirm-password').fill('another-password')
  await page.locator('button[type=submit]').click()
  await expect(page.getByRole('alert')).toBeVisible()
  await expect(page).toHaveURL(/\/auth\/signup$/)

  await page.locator('#confirm-password').fill('a-password-for-the-newcomer')
  await page.locator('button[type=submit]').click()
  await expect(page).toHaveURL(/\/app\/dashboard$/)
  const { user } = await call(page, 'GET', '/api/me/')
  try {
    expect(user).toMatchObject({ username: 'e2e-newcomer', name: 'Sam Newcomer' })
    const inventories = await call(page, 'GET', '/api/inventories/')
    expect(inventories.results ?? inventories).toHaveLength(1)
    // Nothing of the other accounts.
    const entries = await call(page, 'GET', '/api/entries/')
    expect(entries.results ?? entries).toHaveLength(0)
  } finally {
    const administrator = await browser.newContext({ baseURL, storageState: sessionFile })
    const settings = await administrator.newPage()
    await settings.goto('/app/settings')
    await call(settings, 'DELETE', `/api/users/${user.uuid}/`)
    await administrator.close()
  }
})
