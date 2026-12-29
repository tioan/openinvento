import { expect, test } from '@playwright/test'
import { has, hasText, t } from '../support.ts'
import { button, createCollection, expectFitsOnPhone, expectNoSidewaysScrolling, openAsVisitor, openCollectionSettings, pickEntry, publicLinkField, publish } from './helpers.ts'

test.skip(!has('modules/collections/PublicCollectionPage.tsx'), 'no public view of collections')

test('visitors see a public collection until the owner switches it off', async ({ page, browser }) => {
  await createCollection(page, 'Tools for neighbours', ['Cordless drill', 'Bicycle pump'])
  const link = await publish(page)
  await expectFitsOnPhone(page)

  const visitor = await openAsVisitor(browser, link)
  await expect(visitor.getByRole('heading', { name: 'Tools for neighbours' })).toBeVisible()
  await expect(visitor.getByRole('listitem').filter({ hasText: 'Cordless drill' })).toBeVisible()
  await expect(visitor.getByRole('listitem').filter({ hasText: 'Bicycle pump' })).toBeVisible()
  // The photo loads without a session.
  await expect.poll(() => visitor.locator('li img').first().evaluate((image) => (image as unknown as { naturalWidth: number }).naturalWidth)).toBeGreaterThan(0)
  await expectNoSidewaysScrolling(visitor)

  await page.getByRole('button', { name: t('collections.public.hide', { name: 'Bicycle pump' }) }).click()
  await expect(page.getByRole('button', { name: t('collections.public.show', { name: 'Bicycle pump' }) })).toBeVisible()
  await visitor.reload()
  await expect(visitor.getByText('Cordless drill')).toBeVisible()
  await expect(visitor.getByText('Bicycle pump')).toHaveCount(0)

  await openCollectionSettings(page)
  await page.locator('[id^=collection-public-]').first().click()
  await expect(publicLinkField(page)).toHaveCount(0)
  await visitor.reload()
  await expect(visitor.getByRole('heading', { name: t('collections.public.notFound') })).toBeVisible()
  await expectNoSidewaysScrolling(visitor)
})

test('visitors see what is lent out', async ({ page, browser }) => {
  test.skip(!hasText('collections.public.lentOut'), 'no loan status in the public view')

  await createCollection(page, 'Garden and garage', ['Drill bit set', 'Bicycle pump'])
  const link = await publish(page)
  await page.goto('/app/loans')
  await pickEntry(page, 'Drill bit set')
  await page.locator('main form button[type=submit]').click()
  await expect(button(page, 'loans.markReturned')).toBeVisible()

  const visitor = await openAsVisitor(browser, link)
  await expect(visitor.getByRole('listitem').filter({ hasText: 'Drill bit set' })).toContainText(t('collections.public.lentOut'))
  await expect(visitor.getByRole('listitem').filter({ hasText: 'Bicycle pump' })).toContainText(t('collections.public.available'))

  await button(page, 'loans.markReturned').click()
  await expect(button(page, 'loans.markReturned')).toHaveCount(0)
  await visitor.reload()
  await expect(visitor.getByRole('listitem').filter({ hasText: 'Drill bit set' })).toContainText(t('collections.public.available'))
})
