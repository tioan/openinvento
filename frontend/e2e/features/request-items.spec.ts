import { expect, test } from '@playwright/test'
import { day, has, t } from '../support.ts'
import { call } from './api.ts'
import { button, createCollection, expectFitsOnPhone, expectNoSidewaysScrolling, look, openAsVisitor, pickEntry, publish } from './helpers.ts'

test.skip(!has('modules/collections/request-items.ts'), 'no loan requests for several items')

const items = ['Stapler', 'Bicycle pump', 'Battery pack 18 V']

// Leave everything free for the other tests, also after a failure: hooks have a time limit of their own.
test.afterEach(async ({ page }) => {
  const reservations = await call(page, 'GET', '/api/loans/reservations/')
  for (const { id, entry_name: name } of reservations.results ?? reservations) {
    if (items.includes(name)) await call(page, 'POST', `/api/loans/reservations/${id}/cancel/`)
  }
})

test('a visitor asks for several items, and a part of them is accepted', async ({ page, browser }) => {
  // Three pages one after the other, more than the usual limit allows on a busy machine.
  test.slow()
  await createCollection(page, 'Workshop', items)
  const link = await publish(page)
  await page.locator('[id^=collection-requests-]').first().click()
  await expect(page.locator('[id^=collection-requests-][id$=-members]')).toBeVisible()

  const visitor = await openAsVisitor(browser, link)
  await visitor.getByRole('button', { name: t('collections.requests.askFor', { name: 'Stapler' }) }).click()
  const form = visitor.getByRole('dialog')
  await form.locator('input[name=name]').fill('Robin Example')
  await form.getByRole('button', { name: t('collections.requests.chooseMore') }).click()
  await expect(form).toHaveCount(0)
  for (const name of ['Bicycle pump', 'Battery pack 18 V']) await visitor.getByRole('button', { name: t('collections.requests.addNamed', { name }) }).click()
  await expectNoSidewaysScrolling(visitor)
  await look(visitor, 'request-choosing')
  await button(visitor, 'collections.requests.continue').click()

  // What was entered before is still there.
  await expect(form.locator('input[name=name]')).toHaveValue('Robin Example')
  await expect(form.getByRole('listitem')).toHaveCount(3)
  await form.getByRole('spinbutton', { name: t('collections.requests.quantityOf', { name: 'Battery pack 18 V' }) }).fill('2')
  await form.locator('input[type=date]').first().fill(day(3))
  await form.locator('input[type=date]').last().fill(day(5))
  await look(visitor, 'request-same-period')
  await form.getByRole('switch', { name: t('collections.requests.samePeriod') }).click()
  await expect(form.locator('input[type=date]')).toHaveCount(6)
  await form.getByLabel(`${t('collections.requests.lastDay')}: Bicycle pump`).fill(day(9))
  await form.locator('input[name=email]').fill('robin@example.org')
  await expectNoSidewaysScrolling(visitor)
  await look(visitor, 'request-own-periods')
  await form.locator('button[type=submit]').click()
  await form.getByRole('switch', { name: t('visitorRequests.remember') }).click()
  await button(visitor, 'visitorRequests.done').click()
  await expect(button(visitor, 'collections.requests.continue')).toHaveCount(0)
  await expect(visitor.getByRole('link', { name: 'Battery pack 18 V × 2' })).toBeVisible()

  await page.reload()
  const request = page.getByRole('listitem').filter({ hasText: 'robin@example.org' })
  await expect(request.getByText(t('collections.requests.free'))).toHaveCount(3)
  await expectFitsOnPhone(page)
  await look(page, 'request-list')
  await request.getByRole('button', { name: t('visitorRequests.accept'), exact: true }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('checkbox', { checked: true })).toHaveCount(3)

  // Someone else is faster.
  const other = await page.context().newPage()
  await other.goto('/app/loans')
  await button(other, 'loans.mode.reserve').click()
  await pickEntry(other, 'Stapler')
  await other.locator('main form input[type=date]').first().fill(day(4))
  await other.locator('main form input[type=date]').last().fill(day(4))
  await other.locator('main form button[type=submit]').first().click()
  await expect(button(other, 'loans.reservations.cancel')).not.toHaveCount(0)

  await dialog.getByRole('checkbox', { name: 'Bicycle pump' }).uncheck()
  await expectFitsOnPhone(page)
  await look(page, 'request-accept')
  await dialog.getByRole('button', { name: t('visitorRequests.accept'), exact: true }).click()
  await expect(dialog).toContainText(t('collections.requests.missing.title'))
  // With which entry it is and where, once requests say that.
  await expect(dialog.getByRole('listitem')).toContainText('Stapler')
  await look(page, 'request-missing')
  await dialog.getByRole('button', { name: t('collections.requests.missing.acceptRest'), exact: true }).click()
  await expect(dialog).toHaveCount(0)
  await expect(request).toContainText(t('collections.requests.state.partly'))
  await look(page, 'request-decided')

  await visitor.getByRole('link', { name: 'Battery pack 18 V × 2' }).click()
  await expect(visitor.getByRole('heading', { name: t('collections.requests.state.partly') })).toBeVisible()
  await expect(visitor.getByRole('listitem').filter({ hasText: 'Battery pack' })).toContainText(t('collections.requests.state.accepted'))
  await expect(visitor.getByRole('listitem').filter({ hasText: 'Stapler' })).toContainText(t('collections.requests.state.declined'))
  await expectNoSidewaysScrolling(visitor)
  await look(visitor, 'request-status')
})
