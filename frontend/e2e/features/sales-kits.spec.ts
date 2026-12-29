import { expect, test } from '@playwright/test'
import { has, hasText, locale, t } from '../support.ts'
import { answerQuestions, button, createKit, expectAsked, expectFitsOnPhone, look, offerKit, showSales } from './helpers.ts'

test.skip(!has('modules/sales/KitOffers.tsx'), 'kits cannot be sold')

test('sell a kit as a whole and undo it', async ({ page }) => {
  const name = `Bench ${Date.now()}`
  const { clamp, saw } = await createKit(page, name)
  const kit = await offerKit(page, name)
  const price = new Intl.NumberFormat(locale.slice(0, 2), { style: 'currency', currency: 'EUR' }).format(40)
  await expect(kit).toContainText(price)
  await expect(kit).toContainText(t('sales.kits.countForSale_other', { count: 2 }))
  await expectFitsOnPhone(page)

  await kit.getByRole('button', { name: t('sales.sellTitle', { name }), exact: true }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('spinbutton').last()).toHaveValue('40.00')
  await dialog.locator('button[type=submit]').click()
  await expect(kit).toContainText(t('sales.kits.countForSale_one', { count: 1 }))
  await showSales(page, 'sold')
  const sale = page.locator('section[aria-labelledby=sales-sold] li').filter({ hasText: name })
  await expect(sale).toHaveCount(1)
  await expect(sale).toContainText(`${clamp} × 2, ${saw}`)

  await showSales(page, 'kits')
  await kit.getByRole('link', { name: clamp }).click()
  await expect(page.locator('input[name=quantity]')).toHaveValue('4')
  const card = page.locator('section[aria-labelledby^=sales-]')
  await expect(card).toContainText(t('sales.kits.lastSale', { name, date: '' }).replace(/, $/, ''))

  await card.getByRole('link', { name, exact: true }).click()
  await expect(kit).toBeVisible()
  await showSales(page, 'sold')
  const asked = await answerQuestions(page)
  await sale.getByRole('button', { name: t('sales.undoTitle', { name }), exact: true }).click()
  await look(page, 'question-undo-kit-sale')
  await expect(sale).toHaveCount(0)
  if (hasText('sales.undoQuestion.title')) expect(asked[0]).toContain(t('sales.kits.undoQuestion.text', { name }))
  await showSales(page, 'kits')
  await expect(kit).toContainText(t('sales.kits.countForSale_other', { count: 2 }))
})

test('an article that is only sold with its kit', async ({ page }) => {
  const name = `Trestle ${Date.now()}`
  const { clamp } = await createKit(page, name)
  await page.goto('/app/areas')
  await page.getByRole('heading', { name: 'Garage', exact: true }).click()
  await page.getByRole('heading', { name: clamp, exact: true }).click()
  const card = page.locator('section[aria-labelledby^=sales-]')
  await expect(card).toContainText(name)
  await card.getByRole('switch').click()
  await card.locator('select').first().selectOption('offer')
  await card.locator('select').nth(1).selectOption('true')
  await expect(card).toContainText(t('sales.kits.noKitOffered'))
  await button(page, 'sales.save').click()
  await expect(button(page, 'sales.save')).toBeDisabled()
  await expect(button(page, 'sales.sell')).toBeDisabled()
  await expectFitsOnPhone(page)

  // The link chooses a kit that isn't for sale yet.
  await card.getByRole('link', { name, exact: true }).click()
  await expect(page.getByLabel(t('sales.kits.choose'))).toHaveValue(/\d+/)

  const kit = await offerKit(page, name)
  await showSales(page, 'offers')
  const offer = page.locator('section[aria-labelledby=sales-offers] > ul > li').filter({ hasText: clamp })
  await expect(offer).toContainText(t('sales.kits.onlyInKits'))
  await expect(offer.getByRole('button').first()).toBeDisabled()

  await showSales(page, 'kits')
  await kit.getByRole('button', { name: t('sales.kits.holdTitle', { name }), exact: true }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('textbox').fill('For Robin')
  await dialog.locator('button[type=submit]').click()
  await expect(kit).toContainText(`${t('sales.kits.held_one', { count: 1 })}: For Robin`)
  await showSales(page, 'offers')
  await expect(offer).toContainText(t('sales.kits.heldInKits_other', { count: 2 }))
  await expectFitsOnPhone(page)

  // Taking it off sale is refused while a kit is held. Older checkouts ask before they find out.
  await showSales(page, 'kits')
  const withdraw = kit.getByRole('button', { name: `${t('sales.kits.withdraw')}: ${name}` })
  if (!hasText('sales.kits.withdrawQuestion.title')) await answerQuestions(page)
  await withdraw.click()
  await expect(page.getByRole('alert')).toHaveText(t('sales.errors.sales_offer_has_holds'))
  await kit.getByRole('button', { name: t('sales.holdSold'), exact: true }).click()
  await dialog.locator('button[type=submit]').click()
  await expect(kit).not.toContainText('For Robin')
  await expect(kit).toContainText(t('sales.kits.countForSale_one', { count: 1 }))

  // Now it asks, and the kit stays for sale unless the answer is yes.
  const refused = await answerQuestions(page, { accept: false })
  await withdraw.click()
  await look(page, 'question-kit-off-sale')
  await expectAsked(page, refused)
  await expect(withdraw).toBeVisible()
  const asked = await answerQuestions(page)
  await withdraw.click()
  await expect(withdraw).toHaveCount(0)
  if (hasText('sales.kits.withdrawQuestion.title')) {
    expect(asked[0]).toContain(t('sales.kits.withdrawQuestion.title'))
    expect(asked[0]).toContain(t('sales.kits.withdrawQuestion.text', { name }))
  }
})
