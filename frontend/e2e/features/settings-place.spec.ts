import { readFileSync } from 'node:fs'
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import { frontendDirectory, has, hasText, t } from '../support.ts'
import { expectFitsOnBoth, look } from './helpers.ts'
import { openAsMember } from './members.ts'

// Sales is the model: the settings of a module are a page of the inventory settings, and a "Settings" button in the
// header of the module's own page leads there.

const source = (file: string) => has(file) ? readFileSync(path.join(frontendDirectory, file), 'utf8') : ''
const settingsLink = (page: Page, key: string) => page.getByRole('main').getByRole('link', { name: t(key), exact: true })

/** Follow "Settings" in the header of the open page to that part of the inventory settings. */
async function followSettings(page: Page, key: string, section: string) {
  await settingsLink(page, key).click()
  await expect(page).toHaveURL(new RegExp(`/app/inventory-settings/${section}$`))
  // A part that doesn't exist has no heading.
  await expect(page.getByRole('main').getByRole('heading', { level: 2 }).first()).toBeVisible()
}

test('the purchases lead to their settings', async ({ page }) => {
  test.skip(!hasText('purchases.settings.button'), 'no button to the settings of the purchases')
  await page.goto('/app/purchases')
  await expect(settingsLink(page, 'purchases.settings.button')).toBeVisible()
  await look(page, 'settings-place-purchases')
  await expectFitsOnBoth(page)
  await followSettings(page, 'purchases.settings.button', 'purchases')
})

test('the stocktakes lead to their settings', async ({ page }) => {
  test.skip(!hasText('stocktake.toSettings'), 'no button to the settings of the stocktake')
  await page.goto('/app/stocktake')
  await expect(settingsLink(page, 'stocktake.toSettings')).toBeVisible()
  await look(page, 'settings-place-stocktake')
  await expectFitsOnBoth(page)
  await followSettings(page, 'stocktake.toSettings', 'module-stocktake')
  await expect(page.locator('#module-setting-stocktake-interval')).toBeVisible()
})

test('the list of collections leads to the settings of the module', async ({ page }) => {
  test.skip(!source('modules/collections/CollectionsPage.tsx').includes('module-collections'), 'no button to the settings of the collections')
  await page.goto('/app/collections')
  await expect(settingsLink(page, 'collections.toSettings')).toBeVisible()
  await look(page, 'settings-place-collections')
  await expectFitsOnBoth(page)
  await followSettings(page, 'collections.toSettings', 'module-collections')
})

test('the rules for loans are in the inventory settings', async ({ page }) => {
  test.skip(!has('modules/loans/LoanSettingsPage.tsx'), 'no settings page for loans')
  const rule = page.getByRole('switch', { name: t('loans.settings.showNames') })
  await page.goto('/app/loans')
  await expect(page.getByRole('main').getByRole('heading', { name: t('loans.history') })).toBeVisible()
  await expect(rule).toHaveCount(0)
  await look(page, 'settings-place-loans')
  await expectFitsOnBoth(page)
  await followSettings(page, 'loans.toSettings', 'loans')
  await expect(rule).toBeVisible()
  for (const kind of ['lend', 'return']) await expect(page.getByRole('switch', { name: t(`loans.checklists.kinds.${kind}.title`) })).toBeVisible()
  await look(page, 'settings-place-loans-settings')
  await expectFitsOnBoth(page)

  // The lists stay on their own page, which says whether they are asked.
  await page.getByRole('main').getByRole('link', { name: t('loans.settings.toChecklists'), exact: true }).click()
  await expect(page).toHaveURL(/\/app\/loans\/checklists$/)
  await expect(page.getByRole('main').getByRole('link', { name: t('loans.settings.link'), exact: true }).first()).toBeVisible()
  await look(page, 'settings-place-checklists')
  await expectFitsOnBoth(page)
})

test('the calendar link opens from a button of the calendar', async ({ page }) => {
  test.skip(!has('modules/loans/CalendarFeedDialog.tsx'), 'no dialog for the calendar link')
  await page.goto('/app/loans/calendar')
  await page.getByRole('main').getByRole('button', { name: t('loans.feed.open'), exact: true }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: t('loans.feed.create'), exact: true }).click()
  await expect(dialog.getByRole('textbox', { name: t('loans.feed.link'), exact: true })).toHaveValue(/^https?:\/\/.+/)
  await look(page, 'settings-place-calendar-link')
  await expectFitsOnBoth(page)
  await dialog.getByRole('button', { name: t('loans.feed.revoke'), exact: true }).click()
  await expect(dialog.getByRole('button', { name: t('loans.feed.create'), exact: true })).toBeVisible()
  await dialog.getByRole('button', { name: t('actions.close'), exact: true }).click()
  await expect(dialog).toHaveCount(0)
})

test('an Editor only gets the button where the settings are open to them', async ({ page, browser }) => {
  test.skip(!has('modules/loans/LoanSettingsPage.tsx') || !has('src/hooks/use-can.ts'), 'no settings page for loans, or no roles')
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  const member = await openAsMember(browser, page, `settings-${Date.now()}`, 'editor')
  const pages = [['/app/loans', 'loans.toSettings'], ['/app/stocktake', 'stocktake.toSettings'], ['/app/collections', 'collections.toSettings']]
  for (const [address, key] of pages.filter(([, key]) => hasText(key))) {
    await member.goto(address)
    await expect(member.getByRole('main').getByRole('heading', { level: 1 })).toBeVisible()
    await expect(settingsLink(member, key)).toHaveCount(0)
  }
  if (hasText('purchases.settings.button')) {
    // The settings of the purchases tell every member what they may do.
    await member.goto('/app/purchases')
    await expect(settingsLink(member, 'purchases.settings.button')).toBeVisible()
  }
  await member.context().close()
})
