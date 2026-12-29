import { expect, test, type Page } from '@playwright/test'
import { has, locale, t } from '../support.ts'
import { answerQuestions, button, createArticle, createKit, expectAsked, expectFitsOnPhone, look, offerKit, openAsVisitor, publicLinkField, salesSettings, showSales } from './helpers.ts'
import { card, field, line, money, openPurchases, price } from './purchases.ts'

test.skip(!has('modules/sales/CostToSell.tsx'), 'sales do not know what things had cost')

const dialogOf = (page: Page) => page.getByRole('dialog')
const costOf = (page: Page) => dialogOf(page).getByRole('region', { name: t('sales.cost.title'), exact: true })
const saleOf = (page: Page, name: string) => page.locator('section[aria-labelledby=sales-sold] li').filter({ hasText: name })
const offerCard = (page: Page) => page.locator('section[aria-labelledby^=sales-]')
const cost = (kind: 'exact' | 'average' | 'atLeast', amount: number) => t(`sales.cost.${kind}`, { cost: money(amount) })
const difference = (amount: number) => t('sales.cost.difference', {
  difference: new Intl.NumberFormat(locale.slice(0, 2), { style: 'currency', currency: 'EUR', signDisplay: 'exceptZero' }).format(amount),
})

/** Record a purchase of pieces that are in the stock of the open article already. */
async function buy(page: Page, amount: number, quantity = 1, postage = 0, number?: string) {
  await card(page).getByRole('button', { name: t('purchases.record') }).click()
  const dialog = dialogOf(page)
  await field(dialog, 'purchases.fields.shop').fill('Example Shop')
  await field(dialog, 'purchases.line.kind').selectOption('document')
  await field(dialog, 'purchases.line.quantity').fill(String(quantity))
  await price(line(dialog, 1)).fill(String(amount))
  if (postage) await field(dialog, 'purchases.fields.postage', { currency: 'EUR' }).fill(String(postage))
  if (number) {
    await dialog.getByText(t('purchases.pieces.optional'), { exact: true }).click()
    const numbers = dialog.getByRole('textbox', { name: t('articles.pieces.serialNumber'), exact: true })
    await numbers.fill(number)
    await numbers.press('Enter')
    await expect(dialog).toContainText(number)
  }
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
}

/** Put the open article up for sale for 30 euros. */
async function offerArticle(page: Page) {
  await offerCard(page).getByRole('switch').click()
  await offerCard(page).getByRole('spinbutton').first().fill('30')
  const currency = page.getByLabel(t('sales.currency'), { exact: false }).first()
  if (await currency.count()) await currency.selectOption('EUR')
  await button(page, 'sales.save').click()
  await expect(button(page, 'sales.save')).toBeDisabled()
}

test('the cost before the sale, the difference afterwards, and calculating it again', async ({ page }) => {
  const name = `Lamp ${Date.now()}`
  await openPurchases(page)
  await createArticle(page, name, 6)
  await buy(page, 40, 2)
  await buy(page, 40, 1, 4, 'LA-1')
  await offerArticle(page)

  await button(page, 'sales.sell').click()
  // (20 + 20 + 44) / 3
  await expect(costOf(page)).toContainText(cost('average', 28))
  await expect(costOf(page)).toContainText(t('sales.cost.eachOnAverage', {
    average: money(28), lowest: money(20), highest: money(44), last: money(44),
  }))
  await expectFitsOnPhone(page)
  await dialogOf(page).getByRole('checkbox', { name: 'LA-1' }).check()
  await expect(costOf(page)).toContainText(cost('exact', 44))
  await expect(costOf(page)).toContainText(t('sales.cost.onlyOwn_one'))
  await dialogOf(page).getByRole('spinbutton').first().fill('2')
  await expect(costOf(page)).toContainText(cost('average', 72))
  await expect(costOf(page)).toContainText(t('sales.cost.own_one', { count: 1 }))
  await dialogOf(page).getByRole('checkbox').last().check()
  await expectFitsOnPhone(page)
  await dialogOf(page).locator('button[type=submit]').click()
  await expect(dialogOf(page)).toHaveCount(0)

  // A later purchase changes the sale only on demand.
  const article = page.url()
  await buy(page, 16)
  await page.goto('/app/sales?view=sold')
  const sale = saleOf(page, name)
  await expect(sale).toContainText(cost('average', 72))
  await expect(sale).toContainText(difference(-12))
  await expect(page.locator('section[aria-labelledby=sales-sold]')).toContainText(t('sales.cost.differenceHint'))
  await expectFitsOnPhone(page)
  const again = sale.getByRole('button', { name: t('sales.cost.againTitle', { name }), exact: true })
  const refused = await answerQuestions(page, { accept: false })
  await again.click()
  await look(page, 'question-cost-again')
  await expectAsked(page, refused)
  await expect(sale).toContainText(cost('average', 72))
  await answerQuestions(page)
  await again.click()
  // 44 + (20 + 20 + 44 + 16) / 4
  await expect(sale).toContainText(cost('average', 69))
  await expect(sale).toContainText(difference(-9))

  // Undoing the sale leaves the purchases.
  await answerQuestions(page)
  await sale.getByRole('button', { name: t('sales.undoTitle', { name }), exact: true }).click()
  await expect(sale).toHaveCount(0)
  await page.goto(article)
  await expect(card(page).getByRole('link', { name: 'Example Shop' })).toHaveCount(3)
})

test('a kit costs what its articles had cost', async ({ page }) => {
  const name = `Drill set ${Date.now()}`
  await openPurchases(page)
  const { clamp, saw } = await createKit(page, name)
  const open = async (article: string) => {
    await page.goto('/app/areas')
    await page.getByRole('heading', { name: 'Garage', exact: true }).click()
    await page.getByRole('heading', { name: article, exact: true }).click()
  }
  await open(clamp)
  await buy(page, 10)
  const sell = async () => {
    await (await offerKit(page, name)).getByRole('button', { name: t('sales.sellTitle', { name }), exact: true }).click()
  }
  await sell()
  // Two clamps, and a saw without a price.
  await expect(costOf(page)).toContainText(cost('atLeast', 20))
  await expect(costOf(page)).toContainText(`1 × ${saw}`)
  await expect(costOf(page)).toContainText(t('sales.cost.unknown'))
  await expectFitsOnPhone(page)
  await dialogOf(page).locator('button[type=submit]').click()
  await showSales(page, 'sold')
  const sale = saleOf(page, name)
  await expect(sale).toContainText(cost('atLeast', 20))
  await expect(sale).not.toContainText(t('sales.cost.difference', { difference: '' }).trim())
  await expectFitsOnPhone(page)

  await open(saw)
  await buy(page, 15)
  await page.goto('/app/sales?view=sold')
  await answerQuestions(page)
  await sale.getByRole('button', { name: t('sales.cost.againTitle', { name }), exact: true }).click()
  await expect(sale).toContainText(cost('exact', 35))
})

test('without a price the cost is unknown, and visitors never see one', async ({ page, browser }) => {
  const name = `Tripod ${Date.now()}`
  await openPurchases(page)
  await createArticle(page, name, 3)
  await offerArticle(page)
  await button(page, 'sales.sell').click()
  await expect(costOf(page)).toContainText(t('sales.cost.unknown'))
  await dialogOf(page).locator('button[type=submit]').click()
  await expect(dialogOf(page)).toHaveCount(0)
  await buy(page, 17.23)

  await page.goto('/app/sales?view=sold')
  const sale = saleOf(page, name)
  await expect(sale).toContainText(t('sales.cost.unknown'))
  // No question, because there is nothing to lose.
  await sale.getByRole('button', { name: t('sales.cost.againTitle', { name }), exact: true }).click()
  await expect(sale).toContainText(cost('exact', 17.23))
  await expect(sale).toContainText(difference(12.77))

  await page.goto(salesSettings)
  const pageSwitch = page.getByRole('switch', { name: t('sales.public.enable') })
  await pageSwitch.click()
  await dialogOf(page).getByRole('button', { name: t('sales.public.confirm'), exact: true }).click()
  const visitor = await openAsVisitor(browser, await publicLinkField(page).inputValue())
  await expect(visitor.locator('body')).toContainText(name)
  await expect(visitor.locator('body')).not.toContainText(money(17.23))
  await visitor.context().close()
  // The next tests expect a private page.
  await pageSwitch.click()
  await expect(publicLinkField(page)).toHaveCount(0)
})

test('members who may not see purchases see no cost', async ({ page }) => {
  await openPurchases(page)
  await createArticle(page, `Vise ${Date.now()}`, 3)
  await buy(page, 17.23)
  await offerArticle(page)
  // The answer of the server for such a member.
  await page.route('**/sell/cost/', (route) => route.fulfill({ json: { can_see: false } }))
  const asked = page.waitForResponse('**/sell/cost/')
  await button(page, 'sales.sell').click()
  await asked
  await expect(dialogOf(page).locator('button[type=submit]')).toBeEnabled()
  await expect(costOf(page)).toHaveCount(0)
  await expect(dialogOf(page)).not.toContainText(money(17.23))
})

test('the sales card knows the stock after a purchase on the same page', async ({ page }) => {
  await openPurchases(page)
  await createArticle(page, `Antenna ${Date.now()}`, 2)
  await offerArticle(page)
  const summary = (count: number) => t('sales.summary', { forSale: count, quantity: count, rest: 0 })
  await expect(offerCard(page)).toContainText(summary(2))
  const priceField = offerCard(page).getByRole('spinbutton').first()
  await priceField.fill('31')

  await card(page).getByRole('button', { name: t('purchases.record') }).click()
  const dialog = dialogOf(page)
  await field(dialog, 'purchases.fields.shop').fill('Example Shop')
  await field(dialog, 'purchases.line.kind').selectOption('stock')
  await field(dialog, 'purchases.line.quantity').fill('4')
  await price(line(dialog, 1)).fill('8')
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  await expect(offerCard(page)).toContainText(summary(6))
  // What was typed but not saved is still there.
  await expect(priceField).toHaveValue('31')
})
