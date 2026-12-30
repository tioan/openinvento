import { expect, test, type Page } from '@playwright/test'
import { hasText, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { button, collectionSettings } from './helpers.ts'

// The findings of the review of upstream PR #317 that show in the web app, as the fork has them.
test.skip(!hasText('collections.errors.members'), 'without the review fixes for the pages of a collection')

let fixtures: Fixtures
let id: string
// What a test has deleted itself.
let gone: string[] = []
test.beforeEach(async ({ page }) => {
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  fixtures = new Fixtures(page, (await selectedInventory(page)).uuid)
  id = String(Date.now())
})
test.afterEach(async () => {
  await fixtures.remove(gone)
  gone = []
})

const alert = (page: Page) => page.getByRole('main').getByRole('alert')

test('a list that could not be loaded shows the error with a retry, not the empty text', async ({ page }) => {
  const name = `Review list ${id}`
  await fixtures.create('collections', { name })
  let fail = true
  await page.route(/\/api\/collections\/\?inventory=/, (route) => (fail ? route.abort() : route.continue()))
  await page.goto('/app/collections')

  await expect(alert(page)).toHaveText(t('collections.errors.load'))
  await expect(page.getByText(t('collections.empty'))).toHaveCount(0)
  fail = false
  await button(page, 'collections.retry').click()
  await expect(page.getByRole('main').getByRole('link', { name: new RegExp(name) })).toBeVisible()
  await expect(alert(page)).toHaveCount(0)
})

test('members that could not be loaded show as an error, not as an inventory without others', async ({ page }) => {
  const collection = await fixtures.create('collections', { name: `Review members ${id}` })
  let fail = true
  await page.route(/\/api\/inventories\/[^/]+\/members\//, (route) => (fail ? route.abort() : route.continue()))
  await page.goto(collectionSettings(`/app/collections/${collection}`))

  const newOwner = page.locator(`#collection-owner-${collection}`)
  await expect(alert(page)).toHaveText(t('collections.errors.members'))
  await expect(newOwner).toHaveCount(0)
  fail = false
  await button(page, 'collections.retry').click()
  await expect(newOwner).toBeVisible()
  await expect(alert(page)).toHaveCount(0)
})

test('after a takeover that somebody else won, the page shows the owner', async ({ page }) => {
  const collection = await fixtures.create('collections', { name: `Review takeover ${id}` })
  // The first answer says that the owner is gone. In the database the collection has one, so the takeover gets the
  // real 409.
  let first = true
  await page.route(new RegExp(`/api/collections/${collection}/$`), async (route) => {
    if (route.request().method() !== 'GET' || !first) return route.continue()
    first = false
    const response = await route.fetch()
    const body = await response.json()
    return route.fulfill({ response, json: {
      ...body, owner: null, permissions: { ...body.permissions, is_owner: false, can_take_over: true, can_decide: false },
    } })
  })
  await page.goto(collectionSettings(`/app/collections/${collection}`))

  const takeOver = button(page, hasText('publicLink.takeOver') ? 'publicLink.takeOver' : 'collections.takeOver')
  await expect(page.getByText(t('collections.noOwner'))).toBeVisible()
  const answer = page.waitForResponse((response) => response.url().endsWith('/take-over/'))
  await takeOver.click()
  expect((await answer).status()).toBe(409)
  await expect(takeOver).toHaveCount(0)
  await expect(page.getByText(t('collections.noOwner'))).toHaveCount(0)
  await expect(alert(page)).toHaveText(t('collections.errors.collection_has_owner'))
})

test('a deletion that ends after leaving the settings leaves the next page alone', async ({ page }) => {
  const name = `Review deletion ${id}`
  const collection = await fixtures.create('collections', { name })
  gone = [collection]
  let release = () => {}
  const held = new Promise<void>((resolve) => { release = resolve })
  await page.route(new RegExp(`/api/collections/${collection}/$`), async (route) => {
    if (route.request().method() === 'DELETE') await held
    return route.continue()
  })
  // The links of the sidebar load the page anew, so move inside the app: the card, the link to the settings, back.
  await page.goto('/app/collections')
  await page.getByRole('main').getByRole('link', { name: new RegExp(name) }).click()
  await expect(page.getByRole('heading', { name, level: 1 })).toBeVisible()
  await page.getByRole('main').getByRole('link', { name: t('collections.toSettings'), exact: true }).click()
  await expect(page).toHaveURL(new RegExp(`/app/collections/${collection}/settings$`))

  page.once('dialog', (dialog) => void dialog.accept())
  const asked = page.waitForRequest((request) => request.method() === 'DELETE' && request.url().endsWith(`${collection}/`))
  const deleted = page.waitForResponse((response) => response.request().method() === 'DELETE' && response.url().endsWith(`${collection}/`))
  await button(page, 'collections.delete').click()
  await asked
  await page.goBack()
  await expect(page.getByRole('heading', { name, level: 1 })).toBeVisible()
  release()
  expect((await deleted).status()).toBe(204)
  // Nothing on the page tells that the answer was handled, so give the navigation the time to happen.
  await page.waitForTimeout(1000)
  await expect(page).toHaveURL(new RegExp(`/app/collections/${collection}$`))
})

test('an entry of a collection of another inventory opens with that inventory selected', async ({ page }) => {
  const club = new Fixtures(page, (await call(page, 'POST', '/api/inventories/', { name: `Club ${id}` })).uuid)
  try {
    const name = `Review lamp ${id}`
    const lamp = await club.entry(name)
    const collection = await club.create('collections', { name: `Review elsewhere ${id}` })
    await call(page, 'POST', `/api/collections/${collection}/entries/`, { entries: [lamp] })
    await page.goto(`/app/collections/${collection}`)
    expect((await selectedInventory(page)).uuid).toBe(fixtures.inventory)

    const link = page.getByRole('main').getByRole('link', { name: new RegExp(name) })
    await link.click()
    await expect(page).toHaveURL(new RegExp(`/app/articles/${lamp}`))
    await expect(page.getByRole('heading', { name }).first()).toBeVisible()
    expect((await selectedInventory(page)).uuid).toBe(club.inventory)

    // With that inventory selected it is a link inside the app again, without a page load.
    await page.goBack()
    await expect(link).toBeVisible()
    await page.evaluate(() => { (window as unknown as { stays: boolean }).stays = true })
    await link.click()
    await expect(page.getByRole('heading', { name }).first()).toBeVisible()
    expect(await page.evaluate(() => (window as unknown as { stays?: boolean }).stays)).toBe(true)
  } finally {
    await call(page, 'DELETE', `/api/inventories/${club.inventory}/?include_busy=true`)
  }
})

for (const [how, options] of Object.entries({
  'with a key held': { modifiers: ['ControlOrMeta'] }, 'with the middle button': { button: 'middle' },
} as const)) test(`an entry of another inventory opened in a new tab ${how} switches both tabs to it`, async ({ page }) => {
  const club = new Fixtures(page, (await call(page, 'POST', '/api/inventories/', { name: `Club tabs ${id}` })).uuid)
  try {
    const name = `Review tab lamp ${id}`
    const hall = await club.entry(`Hall ${id}`, { type: 'area' })
    const lamp = await club.entry(name, { parent: hall })
    const collection = await club.create('collections', { name: `Review tabs ${id}` })
    await call(page, 'POST', `/api/collections/${collection}/entries/`, { entries: [lamp] })
    await page.goto(`/app/collections/${collection}`)
    // The list of areas in the sidebar is closed at first.
    await page.getByRole('button', { name: t('sidebar.areas'), exact: true }).click()
    const areaLinks = page.locator('[data-slot="sidebar"] a[href^="/app/areas/"]')
    await expect(areaLinks.filter({ hasText: 'Garage' })).toBeVisible()

    const opened = page.context().waitForEvent('page')
    await page.getByRole('main').getByRole('link', { name: new RegExp(name) }).click(options)
    const tab = await opened
    await expect(tab).toHaveURL(new RegExp(`/app/articles/${lamp}`))
    await expect(tab.getByRole('heading', { name }).first()).toBeVisible()
    await tab.close()

    // The selection is shared by the tabs, so the areas beside the collection are those of its inventory now.
    await expect(page).toHaveURL(new RegExp(`/app/collections/${collection}$`))
    await expect(areaLinks).toHaveText([new RegExp(`Hall ${id}`)])
  } finally {
    await call(page, 'DELETE', `/api/inventories/${club.inventory}/?include_busy=true`)
  }
})
