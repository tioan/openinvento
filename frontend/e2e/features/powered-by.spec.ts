import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { createArticle, createCollection, expectNoSidewaysScrolling, openAsVisitor, publish, takeScreenshot } from './helpers.ts'

test.skip(!has('src/components/powered-by.tsx'), 'public pages do not name OpenInvento')

async function expectPoweredBy(page: Page) {
  const footer = page.locator('main footer')
  await expect(footer).toHaveText(`${t('poweredBy')} OpenInvento`)
  const link = footer.getByRole('link', { name: 'OpenInvento', exact: true })
  await expect(link).toHaveAttribute('href', 'https://openinvento.github.io/landingpage/')
  await expect(link).toHaveAttribute('rel', 'noopener noreferrer')
  await footer.scrollIntoViewIfNeeded()
  await expectNoSidewaysScrolling(page)
  await takeScreenshot(page)
}

test('the contact page names OpenInvento', async ({ page, browser }) => {
  await createArticle(page, `Flute ${Date.now()}`, 1)
  const uuid = new URL(page.url()).pathname.split('/').filter(Boolean).pop()!
  const entry = await (await page.request.get(`/api/entries/${uuid}/`)).json()
  const inventories = await (await page.request.get('/api/inventories/')).json()
  const inventory = (inventories.results ?? inventories).find((item: { uuid: string }) => item.uuid === (entry.inventory?.uuid ?? entry.inventory))
  const card = page.locator('section[aria-labelledby^=publicpage-]')
  await card.getByRole('switch').click()
  await expect(card.getByRole('switch')).toBeChecked()
  await page.waitForLoadState('networkidle')
  await expectPoweredBy(await openAsVisitor(browser, `/i/${inventory.identifier}/${entry.identifier}`))
})

test('public collections name OpenInvento', async ({ page, browser }) => {
  test.skip(!has('modules/collections/PublicCollectionPage.tsx'), 'no public collections')
  const name = `Harp ${Date.now()}`
  await createArticle(page, name, 1)
  await createCollection(page, `Music ${name}`, [name])
  await expectPoweredBy(await openAsVisitor(browser, await publish(page)))
})

test('the sales page and the page of a request name OpenInvento, also when there is nothing to see', async ({ browser }) => {
  test.skip(!has('modules/sales/PublicSalesPage.tsx'), 'no sales page')
  for (const address of ['/public/sales/none', '/public/sales/requests/none']) await expectPoweredBy(await openAsVisitor(browser, address))
})
