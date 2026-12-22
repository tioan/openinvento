import { expect, test } from '@playwright/test'
import { day, has, t } from '../support.ts'
import { button, createCollection, expectFitsOnPhone, expectNoSidewaysScrolling, openAsVisitor, publish } from './helpers.ts'

test.skip(!has('modules/collections/LoanRequestDialog.tsx'), 'no loan requests by visitors')

test('a visitor asks to borrow something and finds the answer again', async ({ page, browser }) => {
  await createCollection(page, 'Things to borrow', ['Cordless drill'])
  const link = await publish(page)
  await page.locator('[id^=collection-requests-]').first().click()
  await expect(page.locator('[id^=collection-requests-][id$=-members]')).toBeVisible()

  const visitor = await openAsVisitor(browser, link)
  await visitor.getByRole('button', { name: t('collections.requests.askFor', { name: 'Cordless drill' }) }).click()
  const form = visitor.getByRole('dialog')
  await form.locator('input[type=date]').first().fill(day(3))
  await form.locator('input[type=date]').last().fill(day(5))
  await form.locator('input[name=name]').fill('Robin Example')
  await form.locator('input[name=email]').fill('robin@example.org')
  await form.locator('textarea[name=message]').fill('For a shelf')
  await expectNoSidewaysScrolling(visitor)
  await form.locator('button[type=submit]').click()

  const requestLink = await form.getByRole('textbox', { name: t('collections.requests.link') }).inputValue()
  await form.getByRole('switch').click()
  await button(visitor, 'collections.requests.done').click()
  const remembered = visitor.getByRole('link', { name: 'Cordless drill' })
  await expect(remembered).toBeVisible()
  await expectNoSidewaysScrolling(visitor)
  expect(new URL(requestLink).pathname).toBe(await remembered.getAttribute('href'))

  await page.reload()
  const request = page.getByRole('listitem').filter({ hasText: 'robin@example.org' })
  await expect(request).toContainText('For a shelf')
  await expectFitsOnPhone(page)
  await request.getByRole('button', { name: t('collections.requests.accept'), exact: true }).click()
  await page.getByRole('dialog').locator('textarea').fill('Please ring at number 7')
  await page.getByRole('dialog').getByRole('button', { name: t('collections.requests.accept'), exact: true }).click()
  await expect(request).toContainText(t('collections.requests.state.accepted'))

  await remembered.click()
  await expect(visitor.getByRole('heading', { name: t('collections.requests.state.accepted') })).toBeVisible()
  await expect(visitor.getByText('Please ring at number 7')).toBeVisible()
  await expectNoSidewaysScrolling(visitor)

  // Accepting reserves the entry.
  await page.goto('/app/loans')
  await expect(page.getByRole('main')).toContainText('Robin Example')
  // Leave it free for the other tests.
  await button(page, 'loans.reservations.cancel').click()
  await expect(button(page, 'loans.reservations.cancel')).toHaveCount(0)
})
