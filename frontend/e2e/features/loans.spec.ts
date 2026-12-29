import { expect, test } from '@playwright/test'
import { day, has, hasText, t } from '../support.ts'
import { button, expectFitsOnPhone, pickEntry, showLoans } from './helpers.ts'

test('a reservation shows up in the list and in the calendar', async ({ page }) => {
  test.skip(!has('modules/loans/ReservationList.tsx'), 'no reservations')
  await page.goto('/app/loans')
  await button(page, 'loans.mode.reserve').click()
  await pickEntry(page, 'Stapler')
  await page.locator('main form input[type=date]').first().fill(day(0))
  await page.locator('main form input[type=date]').last().fill(day(2))
  await page.locator('main form button[type=submit]').click()
  // The page opens the list that got the row.
  if (hasText('loans.lists.label')) await expect(page).toHaveURL(/\/app\/loans\?view=reservations$/)
  const reservation = page.locator('div.border-b').filter({ hasText: 'Stapler' })
  await expect(reservation).toBeVisible()
  await expectFitsOnPhone(page)

  if (has('modules/loans/CalendarPage.tsx')) {
    await page.goto('/app/loans/calendar')
    await expect(page.locator('section p').filter({ hasText: 'Stapler' })).toBeVisible()
    await expectFitsOnPhone(page)
  }
  await page.goto('/app/loans')
  await showLoans(page, 'reservations')
  await reservation.getByRole('button', { name: t('loans.reservations.cancel'), exact: true }).click()
  await expect(reservation).toHaveCount(0)
})

test('a kit is lent out and returned as a whole', async ({ page }) => {
  test.skip(!has('modules/loans/KitsPage.tsx'), 'no kits')
  await page.goto('/app/loans/kits')
  await button(page, 'loans.kits.new').click()
  await page.locator('main form input').first().fill('Workshop kit')
  await pickEntry(page, 'Battery pack 18 V')
  await pickEntry(page, 'Bicycle pump')
  await page.locator('main form button[type=submit]').click()
  await expect(page.getByRole('heading', { name: 'Workshop kit' })).toBeVisible()
  await expectFitsOnPhone(page)

  await button(page, 'loans.kits.lend').click()
  await page.locator('main form button[type=submit]').click()
  await expect(page).toHaveURL(/\/app\/loans$/)
  await expect(page.getByText('Workshop kit')).toBeVisible()
  await expectFitsOnPhone(page)
  await button(page, 'loans.kits.returnAll').click()
  await expect(button(page, 'loans.kits.returnAll')).toHaveCount(0)
})
