import { expect, type Locator, type Page } from '@playwright/test'
import { hasText, locale, t } from '../support.ts'
import { button, expectFitsOnPhone } from './helpers.ts'

export const money = (amount: number) => new Intl.NumberFormat(locale.slice(0, 2), { style: 'currency', currency: 'EUR' }).format(amount)
export const card = (page: Page) => page.locator('section[aria-labelledby^=purchases-]')
export const line = (dialog: Locator, number: number) => dialog.getByRole('group', { name: t('purchases.line.number', { number }), exact: true })
/** A field by the start of its label. Hints below a field belong to the label too. */
export const field = (part: Locator, key: string, values?: Record<string, string>) =>
  part.getByLabel(new RegExp(`^\\s*${t(key, values).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`)).first()
export const price = (part: Locator) => field(part, 'purchases.line.price', { currency: 'EUR' })
export const total = (amount: number) => t('purchases.total', { total: money(amount) })

export type PurchasesView = 'list' | 'value' | 'disposals' | 'report' | 'export' | 'changes'
// Older checkouts open the views with links below the header.
const viewLinks = { value: 'purchases.value.toOverview', disposals: 'purchases.disposals.title', report: 'purchases.report.title', export: 'purchases.export.title', changes: 'purchases.changes.title' }
/** Whether the views of the purchases page are buttons that stay on the page. */
export const hasViewButtons = hasText('purchases.views.label')
/** What opens another view of the purchases page. */
export const purchasesView = (page: Page, view: PurchasesView) => hasViewButtons
  ? page.getByRole('group', { name: t('purchases.views.label'), exact: true }).getByRole('button', { name: t(`purchases.views.${view}`), exact: true })
  : page.getByRole('link', { name: t(view === 'list' ? 'purchases.backToList' : viewLinks[view]), exact: true })

/** Choose an article or a place in one line of the form. */
export async function pick(page: Page, part: Locator, key: string, name: string) {
  const input = field(part, key)
  await input.click()
  await input.fill(name)
  await page.locator('[data-slot=combobox-content]').getByRole('option', { name, exact: true }).click()
  await expect(input).toHaveValue(name)
}

/** The first test that needs it sets purchases up, so each one can also run alone. */
export async function openPurchases(page: Page) {
  await page.goto('/app/purchases')
  const setUp = button(page, 'purchases.setUp.confirm')
  await expect(setUp.or(button(page, 'purchases.record')).first()).toBeVisible()
  if (await setUp.count()) {
    await expectFitsOnPhone(page)
    await page.getByLabel(t('purchases.fields.currency'), { exact: false }).selectOption('EUR')
    await setUp.click()
  }
  await expect(button(page, 'purchases.record')).toBeVisible()
}
