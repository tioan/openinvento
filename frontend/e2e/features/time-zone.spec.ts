import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { call, selectedInventory } from './api.ts'

test.skip(!has('src/utils/days.ts'), 'no time zone per inventory')

// 14 hours ahead of UTC and 11 behind: at every moment their days differ from each other.
const EAST = 'Pacific/Kiritimati'
const WEST = 'Pacific/Pago_Pago'

const dayIn = (timeZone: string) => new Intl.DateTimeFormat('en-CA', { timeZone, dateStyle: 'short' }).format(new Date())
const setting = (page: Page) => page.getByLabel(t('settings.inventory.timeZone'))

async function choose(page: Page, timeZone: string) {
  await page.goto('/app/inventory-settings/general')
  const saved = page.waitForResponse((response) => response.request().method() === 'PATCH' && response.url().includes('/api/inventories/'))
  await setting(page).selectOption(timeZone)
  expect((await saved).status()).toBe(200)
}

async function firstDayOffered(page: Page) {
  await page.goto('/app/loans')
  await page.getByRole('button', { name: t('loans.mode.reserve'), exact: true }).click()
  return page.locator('input[type=date]').first().getAttribute('min')
}

test.afterEach(async ({ page }) => {
  const { uuid } = await selectedInventory(page)
  await call(page, 'PATCH', `/api/inventories/${uuid}/`, { time_zone: '' })
})

test('the time zone of an inventory decides which day it is', async ({ page }) => {
  await page.goto('/app/dashboard')
  await choose(page, EAST)
  await page.reload()
  await expect(setting(page)).toHaveValue(EAST)
  await expect.poll(() => firstDayOffered(page)).toBe(dayIn(EAST))

  await choose(page, WEST)
  await expect.poll(() => firstDayOffered(page)).toBe(dayIn(WEST))

  // Without one it is the day of the browser again.
  await choose(page, '')
  const ofBrowser = await page.evaluate(() => new Intl.DateTimeFormat('en-CA', { dateStyle: 'short' }).format(new Date()))
  await expect.poll(() => firstDayOffered(page)).toBe(ofBrowser)
})
