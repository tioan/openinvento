import { readFileSync } from 'node:fs'
import { expect, test } from '@playwright/test'
import { t } from '../support.ts'
import { selectedInventory } from './api.ts'

const text = (key: string, values = {}) => t(`settings.inventory.${key}`, values)

test('the form of the Homebox import sends what it needs and shows the result', async ({ page }) => {
  await page.goto('/app/inventory-settings/data')
  const { uuid } = await selectedInventory(page)
  const sent: unknown[] = []
  let answer: { status: number; json: object } = { status: 400, json: { detail: 'It did not work.' } }
  // Only the form is tested here. What the import does is in the tests of the backend.
  await page.route(`**/api/inventories/${uuid}/import/`, (route) => {
    // Which sources there are comes from the backend.
    if (route.request().method() === 'GET') return route.fallback()
    sent.push(route.request().postDataJSON())
    return route.fulfill(answer)
  })
  const start = page.getByRole('button', { name: text('importAction'), exact: true })
  await expect(start).toBeDisabled()
  await page.getByLabel(text('homeboxUrl')).fill(' https://homebox.example.com ')
  await page.getByLabel(text('homeboxToken')).fill('not-a-real-token')

  page.once('dialog', (dialog) => dialog.dismiss())
  await start.click()
  expect(sent).toEqual([])

  page.on('dialog', (dialog) => dialog.accept())
  await start.click()
  await expect(page.getByRole('main').getByRole('alert')).toBeVisible()
  await expect(page.getByLabel(text('homeboxToken'))).toHaveValue('not-a-real-token')

  answer = { status: 200, json: { created: 3 } }
  await start.click()
  await expect(page.getByRole('main').getByRole('status')).toContainText('3')
  await expect(page.getByRole('main').getByRole('alert')).toHaveCount(0)
  await expect(page.getByLabel(text('homeboxToken'))).toHaveValue('')
  const request = { source: 'homebox', credentials: { base_url: 'https://homebox.example.com', token: 'not-a-real-token' } }
  expect(sent).toEqual([request, request])
})

test('an administrator downloads a backup of the instance', async ({ page }) => {
  await page.goto('/app/settings')
  const button = page.getByRole('button', { name: t('settings.admin.downloadBackup') })
  const parts = page.getByRole('main').getByRole('navigation').getByRole('button')
  await expect(parts.first()).toBeVisible()
  await parts.filter({ hasText: t('settings.admin.maintenance') }).first().click()
  const download = page.waitForEvent('download')
  await button.click()
  const file = await download
  expect(file.suggestedFilename()).toMatch(/^openinvento-instance-backup.*\.zip$/)
  const content = readFileSync(await file.path())
  expect(content.subarray(0, 2).toString()).toBe('PK')
  expect(content.includes('db.sqlite3')).toBe(true)
  await expect(button).toBeEnabled()
})
