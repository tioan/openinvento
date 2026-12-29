import { expect, test, type Page } from '@playwright/test'
import { has, hasText, t } from '../support.ts'
import {
  allowRequests, button, collectionDanger, collectionDangerZone, createCollection, deleteCollectionButton, expectFitsOnBoth,
  expectNoSidewaysScrolling, look, publicLinkField, publish,
} from './helpers.ts'
import { openAsMember } from './members.ts'

test.skip(!has('modules/collections/CollectionSettingsPage.tsx'), 'the settings of a collection are at the end of its page')

const toSettings = (page: Page) => page.getByRole('main').getByRole('link', { name: t('collections.toSettings'), exact: true })
const publicSwitch = (page: Page) => page.getByRole('switch', { name: t('collections.public.enable') })
const ownership = (page: Page) => page.getByRole('heading', { name: t('collections.ownership') })

/** Delete the collection whose page is open, in its settings. */
async function remove(page: Page) {
  await toSettings(page).click()
  page.once('dialog', (dialog) => void dialog.accept())
  await deleteCollectionButton(page).click()
  await expect(page).toHaveURL(/\/app\/collections$/)
}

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
  if (collectionDangerZone) {
    // Deleting has a block of its own, the last one of the page, and has left the block of the owner.
    const sections = page.getByRole('main').locator('section')
    await expect(collectionDanger(page)).toContainText(t('collections.danger.text'))
    await expect(deleteCollectionButton(page)).toBeVisible()
    await expect(sections.last().getByRole('heading', { name: t('collections.danger.title'), exact: true })).toBeVisible()
    await expect(sections.filter({ has: ownership(page) }).last().getByRole('button', { name: t('collections.delete'), exact: true })).toHaveCount(0)
  }
  await publicSwitch(page).click()
  await page.getByRole('dialog').getByRole('button', { name: t('collections.public.confirm'), exact: true }).click()
  const link = await publicLinkField(page).inputValue()
  await expectFitsOnBoth(page)
  await look(page, 'collection-settings')

  // The link to the public view is at the top of the page of the collection.
  await page.getByRole('main').getByRole('link', { name: t('collections.settings.back'), exact: true }).click()
  await expect(page).toHaveURL(address)
  await expect(page.getByRole('link', { name: t('publicLink.open') })).toHaveAttribute('href', link)
  await button(page, 'publicLink.copy').click()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(link)

  // As without https: the browser refuses. The link comes in a field, selected, and the page stays.
  if (hasText('publicLink.copyFailed')) {
    await page.evaluate(() => { navigator.clipboard.writeText = () => Promise.reject(new Error('refused')) })
    await button(page, 'publicLink.copy').click()
    await expect(page.getByRole('alert').filter({ hasText: t('publicLink.copyFailed') })).toBeVisible()
    await expect.poll(() => publicLinkField(page).evaluate((input: HTMLInputElement) => input.value.slice(input.selectionStart ?? 0, input.selectionEnd ?? 0))).toBe(link)
    await expect(page).toHaveURL(address)
  }
  await expectFitsOnBoth(page)

  // Deleted in its settings, it is gone from the list.
  await remove(page)
  await expect(page.getByRole('main').getByText(name)).toHaveCount(0)
})

test('requests of visitors come before the lists of a collection, as on the sales page', async ({ page }) => {
  test.skip(!has('modules/collections/LoanRequestDialog.tsx'), 'no loan requests by visitors')
  await createCollection(page, `Requests at the top ${Date.now()}`, ['Stapler'])
  await publish(page)
  await allowRequests(page)
  const requests = page.getByRole('heading', { name: t('collections.requests.title'), exact: true })
  // The buttons of the lists, or the first heading of a list where the page shows all of them at once.
  const lists = hasText('collections.lists.label')
    ? page.getByRole('group', { name: t('collections.lists.label'), exact: true })
    : page.getByRole('heading', { name: t('collections.entries'), exact: true })
  await expect(requests).toBeVisible()
  expect((await requests.boundingBox())!.y).toBeLessThan((await lists.boundingBox())!.y)
  await expectFitsOnBoth(page)
  await remove(page)
})

test('only the owner of a collection gets the block that deletes it', async ({ page, browser }) => {
  test.skip(!collectionDangerZone, '"Delete collection" is the last line under the owner')
  await createCollection(page, `Danger zone ${Date.now()}`, [])
  const address = page.url()

  // A member who may edit the collection sees who owns it, and nothing to delete it with.
  const member = await openAsMember(browser, page, `no-owner-${Date.now()}`, 'editor')
  await member.goto(`${address}/settings`)
  await expect(ownership(member)).toBeVisible()
  await expect(member.getByRole('heading', { name: t('collections.danger.title'), exact: true })).toHaveCount(0)
  await expect(button(member, 'collections.delete')).toHaveCount(0)
  // The way to the owners page is for administrators of the instance. The page asks who is signed in, so wait for it.
  await member.waitForLoadState('networkidle')
  await expect(member.getByRole('main').getByRole('link', { name: t('collections.owners.open'), exact: true })).toHaveCount(0)
  await expectNoSidewaysScrolling(member)
  await member.context().close()

  await remove(page)
})
