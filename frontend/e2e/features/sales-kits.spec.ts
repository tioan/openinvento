import { expect, test, type Page } from '@playwright/test'
import { has, locale, t } from '../support.ts'
import { button, createArticle, expectFitsOnPhone, pickEntry } from './helpers.ts'

test.skip(!has('modules/sales/KitOffers.tsx'), 'kits cannot be sold')

/** Two new articles, 2 of the first in each kit. Returns their names. */
async function createKit(page: Page, name: string) {
  const [clamp, saw] = [`Clamp ${name}`, `Saw ${name}`]
  await createArticle(page, clamp, 6)
  await createArticle(page, saw, 2)
  await page.goto('/app/loans/kits')
  await button(page, 'loans.kits.new').click()
  await page.locator('main form input').first().fill(name)
  await pickEntry(page, clamp)
  await pickEntry(page, saw)
  await page.locator('main form input[type=number]').first().fill('2')
  await page.locator('main form button[type=submit]').click()
  await expect(page.getByRole('heading', { name, exact: true })).toBeVisible()
  return { clamp, saw }
}

async function offerKit(page: Page, name: string) {
  await page.goto('/app/sales')
  await page.getByLabel(t('sales.kits.choose')).selectOption({ label: name })
  await button(page, 'sales.kits.offer').click()
  const dialog = page.getByRole('dialog')
  await dialog.locator('select').first().selectOption('price')
  await dialog.locator('input[type=number]').fill('40')
  // Only asked as long as the inventory has no currency.
  if (await dialog.locator('select').count() > 1) await dialog.locator('select').last().selectOption('EUR')
  await dialog.getByRole('textbox').last().fill('Everything you need')
  await expectFitsOnPhone(page)
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  return page.locator('section[aria-labelledby=sales-kits] > ul > li').filter({ hasText: name })
}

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
  const sale = page.locator('section[aria-labelledby=sales-sold] li').filter({ hasText: name })
  await expect(sale).toHaveCount(1)
  await expect(sale).toContainText(`${clamp} × 2, ${saw}`)

  await kit.getByRole('link', { name: clamp }).click()
  await expect(page.locator('input[name=quantity]')).toHaveValue('4')
  const card = page.locator('section[aria-labelledby^=sales-]')
  await expect(card).toContainText(t('sales.kits.lastSale', { name, date: '' }).replace(/, $/, ''))

  await card.getByRole('link', { name, exact: true }).click()
  await expect(kit).toBeVisible()
  page.once('dialog', (question) => void question.accept())
  await sale.getByRole('button').click()
  await expect(sale).toHaveCount(0)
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
  const offer = page.locator('section[aria-labelledby=sales-offers] > ul > li').filter({ hasText: clamp })
  await expect(offer).toContainText(t('sales.kits.onlyInKits'))
  await expect(offer.getByRole('button').first()).toBeDisabled()

  await kit.getByRole('button', { name: t('sales.kits.holdTitle', { name }), exact: true }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('textbox').fill('For Robin')
  await dialog.locator('button[type=submit]').click()
  await expect(kit).toContainText(`${t('sales.kits.held_one', { count: 1 })}: For Robin`)
  await expect(offer).toContainText(t('sales.kits.heldInKits_other', { count: 2 }))
  await expectFitsOnPhone(page)

  // Taking it off sale is refused while a kit is held.
  page.once('dialog', (question) => void question.accept())
  await kit.getByRole('button', { name: `${t('sales.kits.withdraw')}: ${name}` }).click()
  await expect(page.getByRole('alert')).toHaveText(t('sales.errors.sales_offer_has_holds'))
  await kit.getByRole('button', { name: t('sales.holdSold'), exact: true }).click()
  await dialog.locator('button[type=submit]').click()
  await expect(kit).not.toContainText('For Robin')
  await expect(kit).toContainText(t('sales.kits.countForSale_one', { count: 1 }))
})
