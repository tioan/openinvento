import { expect, test, type Page } from '@playwright/test'
import { has, hasText, t } from '../support.ts'
import { button, createArticle, createKit, expectFitsOnBoth, offerKit, publicLinkField, salesSettings, showSales } from './helpers.ts'

test.skip(!has('modules/sales/SalesSettingsPage.tsx'), 'the sales settings are on the sales page')

// More than one step of the list, which grows while you scroll.
const COUNT = 30

const pageSwitch = (page: Page) => page.getByRole('switch', { name: t('sales.public.enable') })
const toSettings = (page: Page) => page.getByRole('main').getByRole('link', { name: t('sales.toSettings'), exact: true })
const list = (page: Page, name: 'offers' | 'kits' | 'sold') =>
  page.getByRole('group', { name: t('sales.lists.label') }).getByRole('button', { name: t(`sales.lists.${name}`), exact: true })

/** Call the API with the session of the page. */
async function call(page: Page, method: string, url: string, data?: object) {
  const token = (await page.context().cookies()).find((cookie) => cookie.name === 'csrftoken')?.value ?? ''
  const response = await page.request.fetch(url, { method, data, headers: { 'X-CSRFToken': token, Referer: page.url() } })
  expect(response.ok(), `${method} ${url}: ${response.status()} ${await response.text()}`).toBe(true)
  return response.status() === 204 ? null : response.json()
}

const created: string[] = []

/** The page belongs to the inventory, so other tests see whether it is public. */
async function makePrivate(page: Page) {
  await page.goto(salesSettings)
  await expect(pageSwitch(page)).toBeVisible()
  if (await pageSwitch(page).isChecked()) await pageSwitch(page).click()
  await expect(publicLinkField(page)).toHaveCount(0)
}

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: 'wait' })
  await makePrivate(page)
  for (const uuid of created.splice(0)) await call(page, 'DELETE', `/api/entries/${uuid}/`)
})

test('the settings are at the top of the sales page, however long the list of offers is', async ({ page, context }) => {
  test.setTimeout(60_000)
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  // The tests of the requests leave it public.
  await makePrivate(page)
  await page.goto('/app/sales')
  await expect(list(page, 'offers')).toHaveAttribute('aria-pressed', 'true')
  const inventories = await call(page, 'GET', '/api/inventories/')
  const inventory = (inventories.results ?? inventories)[0].uuid
  const name = `Many ${Date.now()}`
  for (let number = 1; number <= COUNT; number += 1) {
    const entry = await call(page, 'POST', '/api/entries/', { name: `${name} ${number}`, type: 'article', inventory, quantity: 1 })
    created.push(entry.uuid)
    await call(page, 'PUT', `/api/sales/entries/${entry.uuid}/`, { price: null })
  }
  await page.reload()
  await expect(page.locator('section[aria-labelledby=sales-offers]').getByRole('listitem').first()).toBeVisible()

  // Without any scrolling. Nothing to share while the page is private.
  await expect(toSettings(page)).toBeInViewport()
  await expect(pageSwitch(page)).toHaveCount(0)
  await expect(page.getByRole('link', { name: t('publicLink.open') })).toHaveCount(0)
  await expectFitsOnBoth(page)
  await toSettings(page).click()
  await expect(page).toHaveURL(new RegExp(`${salesSettings}$`))
  await expect(pageSwitch(page)).toBeInViewport()
  await expect(page.getByLabel(t('sales.currency'), { exact: true })).toBeVisible()
  await pageSwitch(page).click()
  await page.getByRole('dialog').getByRole('button', { name: t('sales.public.confirm'), exact: true }).click()
  const link = await publicLinkField(page).inputValue()
  await expectFitsOnBoth(page)

  // The link to the public page is at the top of the sales page.
  await page.goto('/app/sales')
  await expect(page.getByRole('link', { name: t('publicLink.open') })).toHaveAttribute('href', link)
  await button(page, 'publicLink.copy').click()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(link)

  // As without https: the browser refuses. The link comes in a field, selected, and the page stays.
  if (hasText('publicLink.copyFailed')) {
    await page.evaluate(() => { navigator.clipboard.writeText = () => Promise.reject(new Error('refused')) })
    await button(page, 'publicLink.copy').click()
    await expect(page.getByRole('alert').filter({ hasText: t('publicLink.copyFailed') })).toBeVisible()
    await expect.poll(() => publicLinkField(page).evaluate((input: HTMLInputElement) => input.value.slice(input.selectionStart ?? 0, input.selectionEnd ?? 0))).toBe(link)
    expect(new URL(page.url()).pathname).toBe('/app/sales')
  }
  await expectFitsOnBoth(page)

  // Also in the inventory settings, like the settings of other modules.
  await page.goto('/app/inventory-settings')
  await page.getByRole('button').filter({ hasText: t('sales.settings.menuDescription') }).click()
  await expect(pageSwitch(page)).toBeChecked()
})

test('the address keeps which list is shown, and an article leads to its kit', async ({ page }) => {
  test.setTimeout(60_000)
  const name = `Bench ${Date.now()}`
  const { clamp } = await createKit(page, name)
  await offerKit(page, name)
  await expectFitsOnBoth(page)

  await showSales(page, 'sold')
  await expect(page).toHaveURL(/\/app\/sales\?view=sold$/)
  await page.reload()
  await expect(list(page, 'sold')).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('section[aria-labelledby=sales-offers]')).toHaveCount(0)
  await showSales(page, 'offers')
  await expect(page).toHaveURL(/\/app\/sales$/)

  await page.goto('/app/areas')
  await page.getByRole('heading', { name: 'Garage', exact: true }).click()
  await page.getByRole('heading', { name: clamp, exact: true }).click()
  await page.locator('section[aria-labelledby^=sales-]').getByRole('link', { name, exact: true }).click()
  await expect(page).toHaveURL(/\/app\/sales#kit-\d+$/)
  await expect(list(page, 'kits')).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('section[aria-labelledby=sales-kits] > ul > li').filter({ hasText: name })).toBeInViewport()
  // The address says it from now on.
  await showSales(page, 'offers')
  await expect(page).toHaveURL(/\/app\/sales$/)
  await expect(list(page, 'offers')).toHaveAttribute('aria-pressed', 'true')
})

test('members who can change nothing are not sent to the settings', async ({ page }) => {
  await createArticle(page, `Crate ${Date.now()}`, 1)
  await page.route(/\/api\/sales\/inventories\/[^/]+\/$/, async (route) => {
    const response = await route.fetch()
    await route.fulfill({
      response,
      json: {
        ...await response.json(),
        is_public: false,
        public_token: null,
        owner: { uuid: '0', name: 'Kim' },
        permissions: { is_owner: false, can_manage: false, can_offer: false, can_take_over: false, can_decide: false },
      },
    })
  })
  await page.goto('/app/sales')
  await expect(list(page, 'sold')).toBeVisible()
  await expect(toSettings(page)).toHaveCount(0)
  // The section of the inventory settings says why there is nothing to do.
  await page.goto(salesSettings)
  await expect(page.getByText(t('sales.settings.nothing'), { exact: true })).toBeVisible()
  await expect(page.getByText(t('sales.public.ownedBy', { name: 'Kim' }))).toBeVisible()
  await expect(pageSwitch(page)).toHaveCount(0)
  await expectFitsOnBoth(page)
})
