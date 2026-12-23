// The first sign-in on a new instance. It also stores the session and fills the inventory for the other tests.
import { execFileSync } from 'node:child_process'
import { expect, test } from '@playwright/test'
import { admin, backendDirectory, python, sessionFile } from './support.ts'

test('first sign-in asks for a new password', async ({ page }) => {
  await page.goto('/')
  await page.locator('#identifier').fill(admin.username)
  await page.locator('#password').fill(admin.initialPassword)
  await page.locator('button[type=submit]').click()

  await expect(page).toHaveURL(/\/auth\/reset$/)
  await page.locator('#new-password').fill(admin.password)
  await page.locator('#confirm-password').fill(admin.password)
  await page.locator('button[type=submit]').click()
  await expect(page).toHaveURL(/\/app\/dashboard$/)

  // The other tests start with this inventory. Without it, they would open the first one by name, also one that a test made.
  await expect.poll(() => page.evaluate(() => localStorage.getItem('selectedInventoryUuid'))).not.toBeNull()
  await page.context().storageState({ path: sessionFile })
})

test('sample data', async ({ playwright, baseURL }) => {
  const api = await playwright.request.newContext({ baseURL, storageState: sessionFile })
  const token = (await api.storageState()).cookies.find((cookie) => cookie.name === 'csrftoken')?.value ?? ''
  const response = await api.post('/api/api-keys/', { data: { name: 'sample data' }, headers: { 'X-CSRFToken': token } })
  expect(response.status()).toBe(201)
  const { key } = await response.json()
  await api.dispose()

  execFileSync(python, ['scripts/seed_test_data.py', '--base-url', `http://127.0.0.1:${process.env.E2E_BACKEND_PORT}`], {
    cwd: backendDirectory,
    env: { ...process.env, OPENINVENTO_API_KEY: key },
  })
})
