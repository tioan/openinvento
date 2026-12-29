import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { button, createArticle, createCollection, createKit, expectFitsOnPhone, expectNoSidewaysScrolling, offerKit, openAsVisitor, openCollectionSettings, publicLinkField, publish, salesSettings, takeScreenshot } from './helpers.ts'

test.skip(!has('modules/sales/CollectionFilter.tsx'), 'the sales page has no filter by collection')

const pageSwitch = (page: Page) => page.getByRole('switch', { name: t('sales.public.enable') })
const heading = (page: Page, name: string) => page.getByRole('heading', { name, exact: true })
const filter = (page: Page) => page.locator('label', { hasText: t('sales.public.collection') }).locator('select')

/** Put the article that is open up for sale for 5 euros. */
async function offerArticle(page: Page) {
  const card = page.locator('section[aria-labelledby^=sales-]')
  await card.getByRole('switch').click()
  await card.getByRole('spinbutton').first().fill('5')
  const currency = page.getByLabel(t('sales.currency'), { exact: false }).first()
  if (await currency.count()) await currency.selectOption('EUR')
  await button(page, 'sales.save').click()
  await expect(button(page, 'sales.save')).toBeDisabled()
}

async function publishSales(page: Page) {
  await page.goto(salesSettings)
  await pageSwitch(page).click()
  await page.getByRole('dialog').getByRole('button', { name: t('sales.public.confirm'), exact: true }).click()
  await expect(publicLinkField(page)).toBeVisible()
  const requests = page.getByRole('switch', { name: t('sales.requests.enable') })
  if (!await requests.isChecked()) await requests.click()
  await expect(requests).toBeChecked()
  return publicLinkField(page).inputValue()
}

test.afterEach(async ({ page }) => {
  // The page belongs to the inventory, so it would stay public for the next test.
  await page.goto(salesSettings)
  await expect(pageSwitch(page)).toBeVisible()
  if (await pageSwitch(page).isChecked()) await pageSwitch(page).click()
  await expect(publicLinkField(page)).toHaveCount(0)
})

test('a link opens the sales page with one collection, and the request survives a change', async ({ page, browser }) => {
  test.setTimeout(60_000)
  const stamp = Date.now()
  const [cable, lens, hardware, optics] = [`Cable ${stamp}`, `Lens ${stamp}`, `Hardware ${stamp}`, `Optics ${stamp}`]
  for (const name of [cable, lens]) {
    await createArticle(page, name, 1)
    await offerArticle(page)
  }
  await createCollection(page, hardware, [cable])
  await publish(page)
  await createCollection(page, optics, [lens])
  const privateCollection = page.url()
  const salesLink = await publishSales(page)

  // Members only get a link to the public one.
  const choice = page.getByLabel(t('sales.public.collectionLink'))
  await expect(choice.locator('option', { hasText: optics })).toHaveCount(0)
  await choice.selectOption({ label: hardware })
  const link = await page.getByRole('textbox', { name: t('sales.public.collectionLinkTo', { name: hardware }) }).inputValue()
  expect(link).toMatch(new RegExp(`^${salesLink}\\?collection=[0-9a-f-]{36}$`))
  await expectFitsOnPhone(page)

  const visitor = await openAsVisitor(browser, link)
  await expect(heading(visitor, cable)).toBeVisible()
  await expect(heading(visitor, lens)).toHaveCount(0)
  await expect(filter(visitor).locator('option:checked')).toHaveText(hardware)
  await expect(filter(visitor).locator('option', { hasText: optics })).toHaveCount(0)
  await expectNoSidewaysScrolling(visitor)
  await takeScreenshot(visitor)

  await visitor.getByRole('button', { name: t('sales.requests.interestedIn', { name: cable }), exact: true }).click()
  await button(visitor, 'sales.requests.chooseMore').click()
  await button(visitor, 'sales.public.showAll').click()
  await expect(heading(visitor, lens)).toBeVisible()
  await expect(visitor).toHaveURL(salesLink)
  await visitor.getByRole('button', { name: t('sales.requests.addNamed', { name: lens }), exact: true }).click()
  await expect(visitor.getByText(t('sales.requests.chosen_other', { count: 2 }))).toBeVisible()

  await visitor.goBack()
  await expect(visitor).toHaveURL(link)
  await expect(heading(visitor, lens)).toHaveCount(0)
  await expect(visitor.getByText(t('sales.requests.chosen_other', { count: 2 }))).toBeVisible()
  await visitor.reload()
  await expect(heading(visitor, cable)).toBeVisible()
  await expect(heading(visitor, lens)).toHaveCount(0)

  // A private collection looks like one that never existed: everything, and no word about it.
  for (const id of [privateCollection.split('/').at(-1), 'nonsense']) {
    await visitor.goto(`${salesLink}?collection=${id}`)
    await expect(heading(visitor, lens)).toBeVisible()
    await expect(heading(visitor, cable)).toBeVisible()
    await expect(filter(visitor)).toHaveValue('')
  }
})

test('a public collection shows prices, and interest goes on at the sales page', async ({ page, browser }) => {
  test.setTimeout(60_000)
  const kit = `Tent ${Date.now()}`
  const { clamp } = await createKit(page, kit)
  await offerKit(page, kit)
  await page.locator('section[aria-labelledby=sales-kits]').getByRole('link', { name: clamp }).click()
  await expect(page.locator('#sales-kits')).toHaveCount(0)
  await offerArticle(page)
  const salesLink = await publishSales(page)

  const collection = `Outdoor ${Date.now()}`
  await createCollection(page, collection, [clamp])
  const publicLink = await publish(page)
  const visitor = await openAsVisitor(browser, publicLink)
  await expect(visitor.getByText(clamp)).toBeVisible()
  const interested = visitor.getByRole('link', { name: t('sales.requests.interestedIn', { name: clamp }), exact: true })
  await expect(interested).toHaveCount(0)

  await openCollectionSettings(page)
  await page.getByRole('switch', { name: t('collections.offers.show') }).click()
  await expect(page.getByRole('switch', { name: t('collections.offers.show') })).toBeChecked()
  await expectFitsOnPhone(page)
  await visitor.reload()
  await expectNoSidewaysScrolling(visitor)
  await takeScreenshot(visitor)
  await interested.click()

  // The article is already in the form, and only once.
  await expect(visitor.getByRole('dialog')).toContainText(clamp)
  await expect(visitor).toHaveURL(new RegExp(`^${salesLink}\\?collection=[0-9a-f-]{36}$`))
  await takeScreenshot(visitor)
  await button(visitor, 'sales.requests.chooseMore').click()
  await expect(heading(visitor, clamp)).toBeVisible()

  // The kit isn't in the collection, so the link to it leaves the filter.
  await visitor.getByRole('link', { name: kit, exact: true }).click()
  await expect(heading(visitor, kit)).toBeInViewport()
  await expect(filter(visitor)).toHaveValue('')
  await expect(visitor.getByText(t('sales.requests.chosen_one', { count: 1 }))).toBeVisible()
})
