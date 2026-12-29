import { expect, test } from '@playwright/test'
import { has, t } from '../support.ts'
import { button, createChecklist, expectFitsOnPhone, pickEntry, showLoans } from './helpers.ts'

test.skip(!has('modules/loans/ChecklistsPage.tsx'), 'no checklists')

test('checklists are asked when lending and returning, and a problem stays on the entry', async ({ page }) => {
  await page.goto('/app/loans/checklists')
  await createChecklist(page, 'lend', 'Laptop 14 inch', 'Charger is in the case')
  await createChecklist(page, 'return', 'Laptop 14 inch', 'Case is clean')

  await page.goto('/app/loans')
  await pickEntry(page, 'Laptop 14 inch')
  await page.locator('main form button[type=submit]').click()
  const dialog = page.getByRole('dialog')
  await expectFitsOnPhone(page)
  // A required question has to be answered.
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toContainText(t('loans.checklists.dialog.missing'))
  await dialog.getByRole('checkbox').check()
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)

  await button(page, 'loans.markReturned').click()
  await dialog.getByRole('button', { name: t('loans.checklists.states.return.problem'), exact: true }).click()
  await dialog.getByRole('textbox').fill('Coffee stains')
  await expectFitsOnPhone(page)
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  await showLoans(page, 'problems')
  await expect(page.getByText('Coffee stains').first()).toBeVisible()
  await expectFitsOnPhone(page)

  await page.goto('/app/search')
  await page.locator('main form input').fill('Laptop 14 inch')
  await page.locator('main form button[type=submit]').click()
  await page.getByRole('heading', { name: 'Laptop 14 inch', exact: true }).click()
  await expect(page.getByText('Coffee stains')).toBeVisible()
  await button(page, 'loans.problems.resolve').click()
  await expect(page.getByText('Coffee stains')).toHaveCount(0)
})
