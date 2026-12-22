import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { button, createCollection, expectNoSidewaysScrolling, openAsVisitor, pickEntry, publish } from './helpers.ts'

const longName = 'Adjustable-telescopic-ladder-with-safety-lock and a storage bag for the wall holder'

/** Not in the area of phone.spec.ts: on main, a long name widens the page of its area (#323). */
async function createArticle(page: Page, name: string) {
  await page.goto('/app/areas')
  await page.getByRole('heading', { name: 'Keller / Sótano', exact: true }).click()
  await page.locator('[data-floating-create-button] > button').click()
  await page.locator('[data-floating-create-button] a[href$="/articles/new"]').click()
  await page.locator('input[name=name]').fill(name)
  await page.locator('button[form=article-create-form]').click()
  await expect(page.getByRole('heading', { name, exact: true })).toBeVisible()
}

async function onPhone(page: Page, path: string, text: string) {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(path)
  await expect(page.getByText(text).first()).toBeAttached()
  await expectNoSidewaysScrolling(page)
  await page.setViewportSize({ width: 1280, height: 720 })
}

test('loans, kits and the calendar fit on a phone with a long name', async ({ page }) => {
  test.skip(!has('modules/loans/KitsPage.tsx'), 'no kits')
  const name = `${longName} 1`
  await createArticle(page, name)
  await page.goto('/app/loans/kits')
  await button(page, 'loans.kits.new').click()
  await page.locator('main form input').first().fill(`Kit ${longName}`)
  await pickEntry(page, name)
  await page.locator('main form button[type=submit]').click()
  await expect(page.getByRole('heading', { name: `Kit ${longName}` })).toBeVisible()
  await onPhone(page, '/app/loans/kits', `Kit ${longName}`)
  await button(page, 'loans.kits.lend').first().click()
  await page.locator('main form button[type=submit]').click()
  await expect(page).toHaveURL(/\/app\/loans$/)
  await onPhone(page, '/app/loans', `Kit ${longName}`)
  await onPhone(page, '/app/loans/calendar', name)
  if (has('modules/loans/ChecklistsPage.tsx')) await onPhone(page, '/app/loans/checklists', t('loans.checklists.title'))
})

test('collections and their public page fit on a phone with a long name', async ({ page, browser }) => {
  test.skip(!has('modules/collections/PublicCollectionPage.tsx'), 'no public view of collections')
  const name = `${longName} 2`
  await createArticle(page, name)
  await createCollection(page, `Collection ${longName}`, [name])
  const link = await publish(page)
  await onPhone(page, new URL(page.url()).pathname, name)
  await onPhone(page, '/app/collections', `Collection ${longName}`)
  const visitor = await openAsVisitor(browser, link)
  await expect(visitor.getByText(name, { exact: true })).toBeVisible()
  await expectNoSidewaysScrolling(visitor)
  if (has('modules/collections/LoanRequestDialog.tsx')) {
    await page.goto(new URL(page.url()).pathname.replace(/\/collections$/, '/collections'))
    await page.getByText(`Collection ${longName}`).first().click()
    await page.locator('[id^=collection-requests-]').first().click()
    await expect(page.locator('[id^=collection-requests-][id$=-members]')).toBeVisible()
    await visitor.reload()
    await visitor.getByRole('button', { name: t('collections.requests.askFor', { name }) }).click()
    await expect(visitor.getByRole('dialog')).toBeVisible()
    await expectNoSidewaysScrolling(visitor)
  }
})
