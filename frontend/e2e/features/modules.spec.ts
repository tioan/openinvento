import { expect, test } from '@playwright/test'
import { has, hasText, incompatibleModule, t } from '../support.ts'
import { call, selectedInventory } from './api.ts'
import { expectFitsOnBoth, openCollectionSettings } from './helpers.ts'

test('a module that does not fit says why and can not be enabled', async ({ page }) => {
  test.skip(!hasText('settings.admin.modules.problems.needs_newer_core'), 'modules have no contract')
  await page.goto('/app/settings')
  await page.getByRole('button', { name: t('settings.admin.modules.title') }).click()
  await expect(page.getByRole('switch', { name: incompatibleModule.name })).toBeDisabled()
  const main = page.getByRole('main')
  await expect(main).toContainText(t('settings.admin.modules.problems.needs_newer_core'))
  await expect(main).toContainText(t('settings.admin.modules.problems.missing', { names: incompatibleModule.requires }))
  await expectFitsOnBoth(page)
})

test('new collections are public in an inventory that wants that', async ({ page }) => {
  test.skip(!has('src/components/settings/ModuleSettingsForm.tsx') || !hasText('collections.newPublicHint'), 'collections have no settings')
  await page.goto('/app/collections')
  await expect(page.getByRole('main').locator('form input').first()).toBeVisible()
  await expect(page.getByText(t('collections.newPublicHint'))).toHaveCount(0)
  const { uuid } = await selectedInventory(page)
  await page.goto('/app/inventory-settings')
  await page.getByRole('button', { name: t('modules.collections.name') }).click()
  const form = page.locator('main form')
  await form.getByRole('switch').click()
  await form.locator('button[type=submit]').click()
  await expect(form.getByRole('status')).toHaveText(t('settings.moduleSettings.saved'))
  await expectFitsOnBoth(page)
  try {
    await page.goto('/app/collections')
    await expect(page.getByText(t('collections.newPublicHint'))).toBeVisible()
    await expectFitsOnBoth(page)
    await page.locator('main form input').fill('Open to everybody')
    await page.locator('main form button[type=submit]').click()
    await expect(page.getByRole('heading', { name: 'Open to everybody', level: 1 })).toBeVisible()
    await openCollectionSettings(page)
    await expect(page.locator('[id^=collection-public-]').first()).toBeChecked()
  } finally {
    await call(page, 'PATCH', `/api/modules/collections/settings/${uuid}/`, { public_default: false })
  }
})
