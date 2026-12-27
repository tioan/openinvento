import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { button, createArticle, createKit, expectFitsOnPhone, offerKit, openAsVisitor, publicLinkField, salesSettings, showSales, visitorText } from './helpers.ts'

test.skip(!has('modules/sales/SoldPieces.tsx'), 'sales do not know pieces')

const offerCard = (page: Page) => page.locator('section[aria-labelledby^=sales-]')
const piecesCard = (page: Page) => page.locator('section[aria-labelledby=article-pieces-heading]')
const dialogOf = (page: Page) => page.getByRole('dialog')
const submit = (page: Page) => dialogOf(page).locator('button[type=submit]')
const choice = (page: Page, name: string) => dialogOf(page).getByRole('checkbox', { name })
const others = (page: Page, count: number) => choice(page, t(count === 1 ? 'sales.whichSold.others_one' : 'sales.whichSold.others_other'))
const saleOf = (page: Page, name: string) => page.locator('section[aria-labelledby=sales-sold] li').filter({ hasText: name })

/** Record pieces of the article that is open. */
async function record(page: Page, ...numbers: string[]) {
  await button(page, 'articles.pieces.record').click()
  const dialog = dialogOf(page)
  const field = dialog.getByRole('textbox', { name: t('articles.pieces.serialNumber'), exact: true })
  for (const [index, number] of numbers.entries()) {
    await field.fill(number)
    await field.press('Enter')
    await expect(dialog.getByRole('listitem')).toHaveCount(index + 1)
  }
  await dialog.getByRole('button', { name: t('articles.pieces.done'), exact: true }).click()
  await expect(piecesCard(page).getByRole('listitem')).toHaveCount(numbers.length)
}

/** Put the article that is open up for sale for 5 euros. */
async function offerArticle(page: Page) {
  const card = offerCard(page)
  await card.getByRole('switch').click()
  await card.getByRole('spinbutton').first().fill('5')
  const currency = page.getByLabel(t('sales.currency'), { exact: false }).first()
  if (await currency.count()) await currency.selectOption('EUR')
  await button(page, 'sales.save').click()
  await expect(button(page, 'sales.save')).toBeDisabled()
}

async function openFromGarage(page: Page, name: string) {
  await page.goto('/app/areas')
  await page.getByRole('heading', { name: 'Garage', exact: true }).click()
  await page.getByRole('heading', { name, exact: true }).click()
}

test('choose the piece that is sold, and undo it', async ({ page }) => {
  const name = `Walkie-talkie ${Date.now()}`
  await createArticle(page, name, 5)
  await record(page, 'WT-1', 'WT-2', 'WT-3')
  await offerArticle(page)

  await button(page, 'sales.sell').click()
  await expect(dialogOf(page)).toContainText(t('sales.whichSold.question_one'))
  await expect(submit(page)).toBeDisabled()
  // With one piece, another choice replaces the first one.
  await others(page, 1).check()
  await choice(page, 'WT-1').check()
  await expect(others(page, 1)).not.toBeChecked()
  await choice(page, 'WT-2').check()
  await expect(choice(page, 'WT-1')).not.toBeChecked()
  await expectFitsOnPhone(page)
  await submit(page).click()
  await expect(dialogOf(page)).toHaveCount(0)

  // The open page of the article knows that the piece is gone.
  await expect(page.locator('input[name=quantity]')).toHaveValue('4')
  await expect(piecesCard(page)).toContainText(t('articles.pieces.recorded', { recorded: 2, quantity: 4 }))
  await expect(piecesCard(page).locator('details')).toContainText('WT-2')

  await page.goto('/app/sales?view=sold')
  const sale = saleOf(page, name)
  await expect(sale).toContainText(t('sales.whichSold.sold_one', { pieces: 'WT-2' }))
  await showSales(page, 'offers')
  const offer = page.locator('section[aria-labelledby=sales-offers] li').filter({ hasText: name })
  await offer.getByRole('button', { name: t('sales.sellTitle', { name }), exact: true }).click()
  await dialogOf(page).getByRole('spinbutton').first().fill('3')
  await expect(choice(page, 'WT-2')).toHaveCount(0)
  await choice(page, 'WT-1').check()
  await expect(submit(page)).toBeDisabled()
  await others(page, 3).check()
  await choice(page, 'WT-3').check()
  await expect(dialogOf(page)).toContainText(t('sales.whichSold.chosen', { chosen: 2, count: 3 }))
  await expectFitsOnPhone(page)
  // Fewer pieces than chosen have to be corrected first.
  await dialogOf(page).getByRole('spinbutton').first().fill('1')
  await expect(submit(page)).toBeDisabled()
  await dialogOf(page).getByRole('spinbutton').first().fill('3')
  await submit(page).click()
  await showSales(page, 'sold')
  await expect(sale).toHaveCount(2)
  await expect(sale.first()).toContainText(t('sales.whichSold.sold_other', { pieces: 'WT-1, WT-3' }))
  await expectFitsOnPhone(page)

  for (const left of [1, 0]) {
    page.once('dialog', (question) => void question.accept())
    await sale.first().getByRole('button', { name: t('sales.undoTitle', { name }), exact: true }).click()
    await expect(sale).toHaveCount(left)
  }
  await showSales(page, 'offers')
  await offer.getByRole('link', { name, exact: true }).click()
  await expect(piecesCard(page)).toContainText(t('articles.pieces.recorded', { recorded: 3, quantity: 5 }))
})

test('without recorded pieces nothing is asked', async ({ page }) => {
  await createArticle(page, `Level ${Date.now()}`, 2)
  await offerArticle(page)
  await button(page, 'sales.sell').click()
  await expect(submit(page)).toBeEnabled()
  await expect(dialogOf(page).getByRole('checkbox')).toHaveCount(0)
})

test('the form shows the quantity after the latest sale', async ({ page }) => {
  await createArticle(page, `Megaphone ${Date.now()}`, 5)
  await record(page, 'MP-1', 'MP-2')
  await offerArticle(page)
  for (const [number, left] of [['MP-1', '4'], ['MP-2', '3']]) {
    await button(page, 'sales.sell').click()
    await choice(page, number).check()
    const loaded = page.waitForResponse((response) => /\/pieces\/$/.test(new URL(response.url()).pathname))
    await submit(page).click()
    await (await loaded).finished()
    await expect(piecesCard(page).locator('details')).toContainText(number)
    await expect(page.locator('input[name=quantity]')).toHaveValue(left)
  }
})

test('a kit asks for the pieces of each article', async ({ page }) => {
  const name = `Repair set ${Date.now()}`
  const { clamp, saw } = await createKit(page, name)
  await openFromGarage(page, clamp)
  await record(page, 'CL-1', 'CL-2')
  await openFromGarage(page, saw)
  await record(page, 'SW-1')
  const kit = await offerKit(page, name)
  await kit.getByRole('button', { name: t('sales.sellTitle', { name }), exact: true }).click()
  await expect(dialogOf(page)).toContainText(`${clamp}: ${t('sales.whichSold.question_other', { count: 2 })}`)
  await expect(dialogOf(page)).toContainText(`${saw}: ${t('sales.whichSold.question_one')}`)
  await choice(page, 'CL-1').check()
  await choice(page, 'CL-2').check()
  await expect(others(page, 2)).toBeDisabled()
  await expect(submit(page)).toBeDisabled()
  await choice(page, 'SW-1').check()
  await expectFitsOnPhone(page)
  await submit(page).click()
  await showSales(page, 'sold')
  await expect(saleOf(page, name)).toContainText(t('sales.whichSold.sold_other', { pieces: `${clamp}: CL-1, CL-2; ${saw}: SW-1` }))
  await expectFitsOnPhone(page)
})

test('the piece for a buyer is chosen at the handover, and the buyer does not see it', async ({ page, browser }) => {
  test.setTimeout(60_000)
  const name = `Label printer ${Date.now()}`
  const email = `robin${Date.now()}@example.org`
  await createArticle(page, name, 2)
  await record(page, 'LP-HIDDEN-1', 'LP-HIDDEN-2')
  await offerArticle(page)

  await page.goto(salesSettings)
  const pageSwitch = page.getByRole('switch', { name: t('sales.public.enable') })
  await expect(pageSwitch).toBeVisible()
  if (!await pageSwitch.isChecked()) {
    await pageSwitch.click()
    await dialogOf(page).getByRole('button', { name: t('sales.public.confirm'), exact: true }).click()
  }
  await expect(publicLinkField(page)).toBeVisible()
  const requestSwitch = page.getByRole('switch', { name: t('sales.requests.enable') })
  if (!await requestSwitch.isChecked()) await requestSwitch.click()
  await expect(page.getByLabel(t(visitorText('retention')))).toBeVisible()

  const visitor = await openAsVisitor(browser, await publicLinkField(page).inputValue())
  await visitor.getByRole('button', { name: t('sales.requests.interestedIn', { name }), exact: true }).click()
  await visitor.locator('input[name=name]').fill('Robin Example')
  await visitor.locator('input[name=email]').fill(email)
  await visitor.getByRole('dialog').locator('button[type=submit]').click()
  const link = visitor.getByRole('dialog').getByRole('textbox', { name: t(visitorText('link')) })
  await expect(link).toHaveValue(/\/public\/sales\/requests\//)
  const status = await link.inputValue()

  await page.goto('/app/sales')
  const request = page.locator('section[aria-labelledby=sales-requests]').getByRole('listitem').filter({ hasText: email })
  await request.getByRole('button', { name: t(visitorText('accept')), exact: true }).click()
  await dialogOf(page).getByRole('button', { name: t(visitorText('accept')), exact: true }).click()
  await request.getByRole('button', { name: t('sales.sellTitle', { name }), exact: true }).click()
  await choice(page, 'LP-HIDDEN-2').check()
  await submit(page).click()
  await showSales(page, 'sold')
  await expect(saleOf(page, name)).toContainText('LP-HIDDEN-2')

  await visitor.goto(status)
  await expect(visitor.getByRole('heading', { name: t('sales.requests.state.sold') })).toBeVisible()
  await expect(visitor.locator('body')).not.toContainText('LP-HIDDEN')

  // The next tests expect a private page.
  await page.goto(salesSettings)
  await pageSwitch.click()
  await expect(publicLinkField(page)).toHaveCount(0)
})
