import { expect, test, type Page } from '@playwright/test'
import { has, hasText, locale, t } from '../support.ts'
import { answerQuestions, button, createArticle, expectAsked, expectFitsOnPhone, look, pickEntry, showSales } from './helpers.ts'

test.skip(!has('modules/sales/OfferCard.tsx'), 'no sales module')

const field = (page: Page, key: string, values?: Record<string, string>) =>
  page.getByLabel(t(key, values), { exact: false }).first()

test('offer an article, keep two pieces, sell some and undo it', async ({ page }) => {
  const name = `Clamp ${Date.now()}`
  await createArticle(page, name, 10)
  const card = page.locator('section[aria-labelledby^=sales-]')

  await card.getByRole('switch').click()
  await field(page, 'sales.pricePerPiece').fill('4.5')
  // Only asked as long as the inventory has no currency.
  if (await field(page, 'sales.currency').count()) await field(page, 'sales.currency').selectOption('EUR')
  await field(page, 'sales.piecesToKeep').fill('2')
  await expect(card).toContainText(t('sales.summary', { forSale: 8, quantity: 10, rest: 2 }))
  await card.getByRole('textbox').last().fill('Hardly used')
  await button(page, 'sales.save').click()
  await expect(button(page, 'sales.save')).toBeDisabled()
  const price = new Intl.NumberFormat(locale.slice(0, 2), { style: 'currency', currency: 'EUR' }).format(4.5)
  await expect(card).toContainText(t('sales.offeredFor', { price }))
  await expectFitsOnPhone(page)

  // The price is filled in. Too many pieces are refused before anything is sent.
  await button(page, 'sales.sell').click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('spinbutton').last()).toHaveValue('4.50')
  await dialog.getByRole('spinbutton').first().fill('9')
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toBeVisible()
  await dialog.getByRole('spinbutton').first().fill('3')
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)

  // The form of the article knows the new quantity, so saving it doesn't bring the sold pieces back.
  await expect(page.locator('input[name=quantity]')).toHaveValue('7')
  await page.locator('input[name=name]').fill(`${name} blue`)
  await page.locator('button[form=article-details-form]').click()
  await expect(page).toHaveURL(/\/app\/areas\/[0-9a-f-]+$/)

  await page.goto('/app/sales')
  const offer = page.locator('section[aria-labelledby=sales-offers] li').filter({ hasText: name })
  await expect(offer).toContainText(t('sales.countForSale_other', { count: 5, quantity: 7 }))
  await showSales(page, 'sold')
  const sale = page.locator('section[aria-labelledby=sales-sold] li').filter({ hasText: name })
  await expect(sale).toHaveCount(1)
  await expectFitsOnPhone(page)

  const asked = await answerQuestions(page)
  await sale.getByRole('button', { name: t('sales.undoTitle', { name }), exact: true }).click()
  await look(page, 'question-undo-sale')
  await expect(sale).toHaveCount(0)
  if (hasText('sales.undoQuestion.title')) expect(asked[0]).toContain(t('sales.undoQuestion.text_other', { count: 3, name }))
  await showSales(page, 'offers')
  await expect(offer).toContainText(t('sales.countForSale_other', { count: 8, quantity: 10 }))
})

test('taking an article off sale asks first, and nothing is asked for an offer that is not saved', async ({ page }) => {
  const name = `Bucket ${Date.now()}`
  await createArticle(page, name, 2)
  const card = page.locator('section[aria-labelledby^=sales-]')
  const forSale = card.getByRole('switch')
  const offered = t('sales.offeredFor', { price: t('sales.giveAway') })
  await forSale.click()
  await expect(forSale).toBeChecked()
  await forSale.click()
  await expect(forSale).not.toBeChecked()
  await forSale.click()
  await card.locator('select').first().selectOption('free')
  await button(page, 'sales.save').click()
  await expect(card).toContainText(offered)

  // Older checkouts take it off sale at once.
  if (hasText('sales.withdrawQuestion.title')) {
    const refused = await answerQuestions(page, { accept: false })
    await forSale.click()
    await look(page, 'question-off-sale')
    await expectAsked(page, refused)
    expect(refused[0]).toContain(t('sales.withdrawQuestion.title'))
    expect(refused[0]).toContain(t('sales.withdrawQuestion.text'))
    await expect(forSale).toBeChecked()
    await expect(card).toContainText(offered)
    await answerQuestions(page)
  }
  await forSale.click()
  await expect(forSale).not.toBeChecked()
  await page.reload()
  await expect(forSale).not.toBeChecked()
  await expect(card).not.toContainText(offered)
})

test('selling the last piece ends the offer', async ({ page }) => {
  const name = `Old lamp ${Date.now()}`
  await createArticle(page, name, 1)
  const card = page.locator('section[aria-labelledby^=sales-]')
  await card.getByRole('switch').click()
  await card.locator('select').first().selectOption('free')
  // One piece can't be divided.
  await expect(card.locator('select')).toHaveCount(1)
  await button(page, 'sales.save').click()
  await expect(card).toContainText(t('sales.offeredFor', { price: t('sales.giveAway') }))

  await page.goto('/app/sales')
  const offer = page.locator('section[aria-labelledby=sales-offers] li').filter({ hasText: name })
  await offer.getByRole('button').first().click()
  await page.getByRole('dialog').locator('button[type=submit]').click()
  await expect(offer).toHaveCount(0)
  await showSales(page, 'sold')
  await expect(page.locator('section[aria-labelledby=sales-sold] li').filter({ hasText: name })).toContainText(t('sales.givenAway'))

  await page.getByRole('link', { name, exact: true }).click()
  await expect(page.locator('input[name=quantity]')).toHaveValue('0')
  await expect(card.getByRole('switch')).not.toBeChecked()
  await expect(card).toContainText(t('sales.soldOut_one', { count: 1, price: t('sales.givenAway'), date: '' }).split(',')[0])
})

test('lent pieces are sold only after their return', async ({ page }) => {
  test.skip(!hasText('sales.lentOut'), 'sales do not know about loans')
  const name = `Ladder ${Date.now()}`
  await createArticle(page, name, 1)
  const card = page.locator('section[aria-labelledby^=sales-]')
  await card.getByRole('switch').click()
  await card.locator('select').first().selectOption('offer')
  await button(page, 'sales.save').click()
  await expect(button(page, 'sales.sell')).toBeEnabled()

  await page.goto('/app/loans')
  await pickEntry(page, name)
  await page.locator('main form button[type=submit]').click()
  await expect(button(page, 'loans.markReturned')).toBeVisible()
  await page.goto('/app/sales')
  const offer = page.locator('section[aria-labelledby=sales-offers] li').filter({ hasText: name })
  await expect(offer).toContainText(t('sales.lentOut', { count: 0 }))
  await expect(offer.getByRole('button').first()).toBeDisabled()
  await expectFitsOnPhone(page)

  await page.goto('/app/loans')
  // The button changes its text while it saves, so wait for the server.
  const returned = page.waitForResponse((response) => response.url().endsWith('/return/') && response.ok())
  await button(page, 'loans.markReturned').click()
  await returned
  await page.goto('/app/sales')
  await expect(offer.getByRole('button').first()).toBeEnabled()
})

test('held pieces are kept for a buyer', async ({ page }) => {
  test.skip(!has('modules/sales/HoldDialog.tsx'), 'pieces cannot be held')
  const name = `Stool ${Date.now()}`
  await createArticle(page, name, 3)
  const card = page.locator('section[aria-labelledby^=sales-]')
  await card.getByRole('switch').click()
  await card.locator('select').first().selectOption('free')
  await button(page, 'sales.save').click()

  await button(page, 'sales.hold').click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('spinbutton').fill('2')
  await dialog.getByRole('textbox').fill('For Robin')
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  await expect(card.locator('li')).toContainText(`${t('sales.held_other', { count: 2 })}: For Robin`)
  await expectFitsOnPhone(page)

  // The offer can't go while pieces are held.
  await card.getByRole('switch').click()
  await expect(card.getByRole('alert')).toHaveText(t('sales.errors.sales_offer_has_holds'))
  await expect(card.getByRole('switch')).toBeChecked()

  // Only one piece is left to lend.
  await page.goto('/app/loans')
  await pickEntry(page, name)
  await page.locator('main form input[type=number]').first().fill('2')
  await page.locator('main form button[type=submit]').click()
  await expect(page.getByText(t('loans.errors.codes.entry_held_for_buyer_quantity', { available: 1 }))).toBeVisible()

  await page.goto('/app/sales')
  const offer = page.locator('section[aria-labelledby=sales-offers] > ul > li').filter({ hasText: name })
  await expect(offer).toContainText('For Robin')
  await expectFitsOnPhone(page)
  await offer.getByRole('button', { name: t('sales.holdSold'), exact: true }).click()
  await expect(dialog.getByRole('spinbutton').first()).toHaveValue('2')
  await dialog.getByRole('spinbutton').first().fill('1')
  await dialog.locator('button[type=submit]').click()
  await expect(offer).toContainText(t('sales.held_one', { count: 1 }))
  const asked = await answerQuestions(page)
  await offer.getByRole('button', { name: t('sales.release'), exact: true }).click()
  await look(page, 'question-release-pieces')
  await expect(offer).not.toContainText('For Robin')
  if (hasText('sales.releaseQuestion.title')) expect(asked[0]).toContain(t('sales.releaseQuestion.title'))
  await expect(offer).toContainText(t('sales.countForSale_other', { count: 2, quantity: 2 }))
})
