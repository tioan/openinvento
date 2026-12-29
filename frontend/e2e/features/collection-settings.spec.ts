import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { button, createCollection, expectFitsOnBoth, publicLinkField } from './helpers.ts'

test.skip(!has('modules/collections/CollectionSettingsPage.tsx'), 'the settings of a collection are at the end of its page')

const toSettings = (page: Page) => page.getByRole('main').getByRole('link', { name: t('collections.toSettings'), exact: true })
const publicSwitch = (page: Page) => page.getByRole('switch', { name: t('collections.public.enable') })
const ownership = (page: Page) => page.getByRole('heading', { name: t('collections.ownership') })

test('the settings of a collection are behind a button at the top of its page', async ({ page, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  const name = `Settings at the top ${Date.now()}`
  await createCollection(page, name, ['Stapler'])
  const address = page.url()

  // Without any scrolling. Nothing to share while the collection is private, and no settings below the entries.
  await expect(toSettings(page)).toBeInViewport()
  await expect(publicSwitch(page)).toHaveCount(0)
  await expect(ownership(page)).toHaveCount(0)
  await expect(page.getByRole('link', { name: t('publicLink.open') })).toHaveCount(0)
  await expectFitsOnBoth(page)

  await toSettings(page).click()
  await expect(page).toHaveURL(`${address}/settings`)
  await expect(page.getByRole('heading', { name: t('collections.settings.title'), level: 1 })).toBeVisible()
  await expect(page.getByRole('main')).toContainText(name)
  await expect(ownership(page)).toBeVisible()
  await publicSwitch(page).click()
  await page.getByRole('dialog').getByRole('button', { name: t('collections.public.confirm'), exact: true }).click()
  const link = await publicLinkField(page).inputValue()
  await expectFitsOnBoth(page)

  // The link to the public view is at the top of the page of the collection.
  await page.getByRole('main').getByRole('link', { name: t('collections.settings.back'), exact: true }).click()
  await expect(page).toHaveURL(address)
  await expect(page.getByRole('link', { name: t('publicLink.open') })).toHaveAttribute('href', link)
  await button(page, 'publicLink.copy').click()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(link)
  await expectFitsOnBoth(page)

  // Deleted in its settings, it is gone from the list.
  await toSettings(page).click()
  page.on('dialog', (dialog) => void dialog.accept())
  await button(page, 'collections.delete').click()
  await expect(page).toHaveURL(/\/app\/collections$/)
  await expect(page.getByRole('main').getByText(name)).toHaveCount(0)
})
