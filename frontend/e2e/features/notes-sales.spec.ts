import { expect, test } from '@playwright/test'
import { has, t } from '../support.ts'
import { Fixtures, publishSales, selectedInventory } from './api.ts'
import { button, expectFitsOnPhone, noteField, openAsVisitor } from './helpers.ts'

test.skip(!has('src/components/notes.tsx'), 'no notes for visitors and for members')

let made: Fixtures
test.beforeEach(async ({ page }) => {
  await page.goto('/app/dashboard')
  made = new Fixtures(page, (await selectedInventory(page)).uuid)
})
test.afterEach(async ({ page }) => {
  // The page belongs to the inventory, so it would stay public for the next test.
  await publishSales(page, made.inventory, false)
  await made.remove()
})

test('the internal note of an offer is for the members, the other one for visitors', async ({ page, browser }) => {
  const stamp = Date.now()
  const name = `Anvil ${stamp}`
  const [forVisitors, internal] = [`Hardly used ${stamp}`, `Not below 5 euros ${stamp}`]
  const internalLine = `${t('notes.internal')}: ${internal}`

  await page.goto(`/app/articles/${await made.entry(name, { quantity: 3 })}`)
  const card = page.locator('section[aria-labelledby^=sales-]')
  await card.getByRole('switch').click()
  await card.locator('select').first().selectOption('free')
  await noteField(card, 'visitors').fill(forVisitors)
  await noteField(card, 'internal').fill(internal)
  await expectFitsOnPhone(page)
  await button(page, 'sales.save').click()
  await expect(button(page, 'sales.save')).toBeDisabled()
  await expect(noteField(card, 'internal')).toHaveValue(internal)

  // The members read it where they decide about the offer: in the list, and when they sell.
  await page.goto('/app/sales')
  const offer = page.locator('section[aria-labelledby=sales-offers] > ul > li').filter({ hasText: name })
  await expect(offer).toContainText(internalLine)
  await expectFitsOnPhone(page)
  await offer.getByRole('button', { name: t('sales.sellTitle', { name }), exact: true }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText(internalLine)
  await expectFitsOnPhone(page)

  // Visitors get the text for them, and nothing of the other one: not on the page and not in what the server sends.
  const link = await publishSales(page, made.inventory)
  const visitor = await openAsVisitor(browser, link)
  const article = visitor.getByRole('listitem').filter({ has: visitor.getByRole('heading', { name, exact: true }) })
  await expect(article).toContainText(forVisitors)
  await expect(visitor.getByText(internal)).toHaveCount(0)
  const sent = await (await visitor.request.get(`/api/sales/public/${link.split('/').pop()}/`)).text()
  expect(sent).toContain(forVisitors)
  expect(sent).not.toContain(internal)
})
