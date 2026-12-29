import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { selectedInventory } from './api.ts'
import { expectFitsOnPhone, look } from './helpers.ts'
import { hasViewButtons, openPurchases, purchasesView, type PurchasesView } from './purchases.ts'

test.skip(!has('modules/purchases/PurchasesCard.tsx'), 'no purchases module')
test.skip(!hasViewButtons, 'the views of the purchases page are links')

const headings: Record<Exclude<PurchasesView, 'list'>, string> = {
  value: 'purchases.value.ofInventory', disposals: 'purchases.disposals.title', report: 'purchases.report.title', export: 'purchases.export.title', changes: 'purchases.changes.title',
}
const shown = (page: Page, view: PurchasesView) => expect(purchasesView(page, view)).toHaveAttribute('aria-pressed', 'true')

test('the views of the purchases page are buttons, and the chosen one stays', async ({ page }) => {
  await page.goto('/app/areas')
  await openPurchases(page)
  await shown(page, 'list')
  await look(page, 'purchases-list')

  for (const view of ['value', 'disposals', 'report', 'export'] as const) {
    await purchasesView(page, view).click()
    await expect(page).toHaveURL(new RegExp(`/app/purchases\\?view=${view}$`))
    await shown(page, view)
    // The pressed button says where one is: no visible heading, and no link back to the list.
    const heading = page.getByRole('heading', { name: t(headings[view]), exact: true, level: 2 })
    await expect(heading).toHaveCount(1)
    await expect(heading).toHaveClass(/sr-only/)
    await expect(page.getByRole('link', { name: t('purchases.backToList'), exact: true })).toHaveCount(0)
    await expectFitsOnPhone(page)
    await look(page, `purchases-${view}`)
  }

  await page.reload()
  await shown(page, 'export')
  await purchasesView(page, 'list').click()
  await expect(page).toHaveURL(/\/app\/purchases$/)
  await shown(page, 'list')

  // Choosing added no steps: the way back leads to the page before the purchases.
  await page.goBack()
  await expect(page).toHaveURL(/\/app\/areas$/)
})

test('a view that is not offered opens the list', async ({ page }) => {
  await openPurchases(page)
  await page.goto('/app/purchases?view=nothing')
  await shown(page, 'list')
  // Old links to a view keep working.
  await page.goto('/app/purchases?view=disposals')
  await shown(page, 'disposals')
})

test('the value of another inventory is left with the next view', async ({ page }) => {
  await openPurchases(page)
  const { uuid } = await selectedInventory(page)
  await page.goto(`/app/purchases?view=value&inventory=${uuid}`)
  await shown(page, 'value')
  await purchasesView(page, 'disposals').click()
  await expect(page).toHaveURL(/\/app\/purchases\?view=disposals$/)
})
