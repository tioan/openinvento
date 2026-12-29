import { expect, test } from '@playwright/test'
import { has, hasText, t } from '../support.ts'
import { call, selectedInventory } from './api.ts'
import { button, expectFitsOnBoth } from './helpers.ts'

test.skip(!has('modules/loans/CalendarFeedSection.tsx'), 'no calendar link')
// The card has the copy button of the public links since it says when copying failed.
test.skip(!hasText('publicLink.copyFailed'), 'the calendar link has a copy button of its own')

test.afterEach(async ({ page }) => {
  await call(page, 'DELETE', `/api/loans/feed/${(await selectedInventory(page)).uuid}/`)
})

test('the calendar link is copied with the button of the public links, which says when that failed', async ({ page, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  await page.goto('/app/loans/calendar')
  await button(page, 'loans.feed.create').click()
  const field = page.getByRole('textbox', { name: t('loans.feed.link'), exact: true })
  const link = await field.inputValue()
  expect(link).toMatch(/\/api\/loans\/ical\/.+\.ics$/)

  await button(page, 'publicLink.copy').click()
  await expect(page.getByRole('status').filter({ hasText: t('publicLink.copied') })).toHaveCount(1)
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(link)
  await expect(page.getByRole('alert')).toHaveCount(0)

  // As without https: the browser refuses. The field is selected, so the person can copy it.
  await page.evaluate(() => { navigator.clipboard.writeText = () => Promise.reject(new Error('refused')) })
  await button(page, 'publicLink.copy').click()
  await expect(page.getByRole('alert')).toHaveText(t('publicLink.copyFailed'))
  expect(await field.evaluate((input: HTMLInputElement) => input.value.slice(input.selectionStart ?? 0, input.selectionEnd ?? 0))).toBe(link)
  await expectFitsOnBoth(page)
})
