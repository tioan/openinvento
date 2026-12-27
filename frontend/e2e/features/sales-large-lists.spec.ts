import { expect, test, type Page } from '@playwright/test'
import { t } from '../support.ts'
import { button, createKit, expectFitsOnPhone, expectNoSidewaysScrolling, hasOne, listText, offerKit, openAsVisitor, publicLinkField, salesSettings, takeScreenshot } from './helpers.ts'

test.skip(!hasOne('modules/sales/ShowMore.tsx', 'src/components/filtered-list/ShowMore.tsx'), 'long lists of offers are shown at once')

const STEP = 24
const COUNT = 30

/** Call the API with the session of the page. */
async function call(page: Page, method: string, url: string, data?: object) {
  const token = (await page.context().cookies()).find((cookie) => cookie.name === 'csrftoken')?.value ?? ''
  const response = await page.request.fetch(url, { method, data, headers: { 'X-CSRFToken': token, Referer: page.url() } })
  expect(response.ok(), `${method} ${url}: ${response.status()} ${await response.text()}`).toBe(true)
  return response.status() === 204 ? null : response.json()
}

const created: string[] = []
// Not only digits: those could also be part of the time in the names.
const label = (number: number) => `no${String(number).padStart(2, '0')}`

/** Many articles for sale. "Aa" puts them before everything else. */
async function offerMany(page: Page, name: string) {
  await page.goto('/app/sales')
  await expect(page.locator('#sales-offers')).toBeAttached()
  const inventories = await call(page, 'GET', '/api/inventories/')
  const inventory = (inventories.results ?? inventories)[0].uuid
  for (let number = 1; number <= COUNT; number += 1) {
    const entry = await call(page, 'POST', '/api/entries/', {
      name: `${name} ${label(number)}`, type: 'article', inventory, quantity: 1,
    })
    created.push(entry.uuid)
    await call(page, 'PUT', `/api/sales/entries/${entry.uuid}/`, { price: null })
  }
  return inventory as string
}

test.afterEach(async ({ page }) => {
  await page.goto(salesSettings)
  const pageSwitch = page.getByRole('switch', { name: t('sales.public.enable') })
  await expect(pageSwitch).toBeVisible()
  if (await pageSwitch.isChecked()) await pageSwitch.click()
  await expect(publicLinkField(page)).toHaveCount(0)
  for (const uuid of created.splice(0)) await call(page, 'DELETE', `/api/entries/${uuid}/`)
})

test('members search a long list and see more of it as they scroll', async ({ page }) => {
  test.setTimeout(60_000)
  const name = `Aa lämp ${Date.now()}`
  await offerMany(page, name)
  await page.reload()
  const offers = page.locator('section[aria-labelledby=sales-offers] > ul > li')
  await expect(offers).toHaveCount(STEP)
  await page.locator('section[aria-labelledby=sales-offers]').getByRole('button', { name: t(listText('showMore')) }).scrollIntoViewIfNeeded()
  await expect(offers.filter({ hasText: `${name} ${label(COUNT)}` })).toBeVisible()

  const search = page.getByRole('searchbox', { name: t('sales.search') })
  // The words in any order, without the accent.
  await search.fill(`${label(COUNT)} lamp ${name.split(' ').at(-1)}`)
  await expect(offers).toHaveCount(1)
  await expect(offers).toContainText(`${name} ${label(COUNT)}`)
  await expect(page.getByText(t(listText('found_one'), { count: 1 }), { exact: true })).toBeVisible()
  await expectFitsOnPhone(page)
  await search.fill('nothing is called like this')
  await expect(offers).toHaveCount(0)
})

test('visitors search a long list, and links lead to what is not shown yet', async ({ page, browser }) => {
  test.setTimeout(60_000)
  const kitName = `Easel ${Date.now()}`
  const { clamp } = await createKit(page, kitName)
  await offerKit(page, kitName)
  const name = `Aa lamp ${Date.now()}`
  const inventory = await offerMany(page, name)
  const { items } = (await call(page, 'GET', `/api/sales/inventories/${inventory}/kits/`)).find((kit: { name: string }) => kit.name === kitName)
  await call(page, 'PUT', `/api/sales/entries/${items.find((item: { entry_name: string }) => item.entry_name === clamp).entry}/`, { price: null })
  await page.goto(salesSettings)
  await page.getByRole('switch', { name: t('sales.public.enable') }).click()
  await page.getByRole('dialog').getByRole('button', { name: t('sales.public.confirm'), exact: true }).click()

  const visitor = await openAsVisitor(browser, await publicLinkField(page).inputValue())
  const articles = visitor.locator('section[aria-labelledby=sales-public-articles] > ul > li')
  await expect(articles).toHaveCount(STEP)
  await expectNoSidewaysScrolling(visitor)
  await visitor.getByRole('link', { name: clamp, exact: true }).click()
  const card = visitor.getByRole('heading', { name: clamp, exact: true })
  await expect(card).toBeInViewport()
  await expect(visitor.locator('li:target')).toContainText(clamp)

  const search = visitor.getByRole('searchbox', { name: t('sales.search') })
  await search.fill(`${name} ${label(7)}`)
  await expect(articles).toHaveCount(1)
  await takeScreenshot(visitor)
  // The kit is found by what is in it.
  await search.fill(clamp)
  await expect(visitor.getByRole('heading', { name: kitName, exact: true })).toBeVisible()
  await search.fill('')
  await expect(articles).toHaveCount(STEP)
  await button(visitor, listText('showMore')).scrollIntoViewIfNeeded()
  await expect(articles.filter({ hasText: `${name} ${label(COUNT)}` })).toHaveCount(1)
})
