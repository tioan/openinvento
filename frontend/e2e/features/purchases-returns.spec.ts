import { expect, test } from '@playwright/test'
import { has, t } from '../support.ts'
import { button, createArticle, expectFitsOnPhone } from './helpers.ts'
import { card, field, line, money, openPurchases, total } from './purchases.ts'

test.skip(!has('modules/purchases/ReturnDialog.tsx'), 'no returns')

test('some pieces go back to the shop, and a mistake is taken back', async ({ page }) => {
  const name = `Bracket ${Date.now()}`
  await openPurchases(page)
  await createArticle(page, name, 1)
  await card(page).getByRole('button', { name: t('purchases.record') }).click()
  const dialog = page.getByRole('dialog')
  await field(dialog, 'purchases.fields.shop').fill('Corner Shop')
  await field(dialog, 'purchases.line.kind').selectOption('stock')
  await field(dialog, 'purchases.line.quantity').fill('5')
  await line(dialog, 1).getByRole('spinbutton').last().fill('50')
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  const article = page.url()
  await card(page).getByRole('link', { name: 'Corner Shop' }).click()

  const main = page.getByRole('main')
  const giveBack = main.getByRole('button', { name: t('purchases.returns.addName', { name }) })
  await giveBack.click()
  const [quantity, refund] = [dialog.getByRole('spinbutton').first(), dialog.getByRole('spinbutton').last()]
  await expect(quantity).toHaveValue('5')
  await quantity.fill('2')
  await refund.fill('60')
  await dialog.locator('button[type=submit]').click()
  await expect(dialog.getByRole('alert')).toHaveText(t('purchases.errors.purchases_refund_too_high'))
  await refund.fill('20')
  await dialog.getByRole('textbox').last().fill('Wrong size')
  await expectFitsOnPhone(page)
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)

  // The receipt still says 50. The three pieces that stay cost the other 30.
  const returns = main.getByRole('list', { name: t('purchases.returns.of', { name }) })
  await expect(returns).toContainText(t('purchases.returns.some_other', { count: 2 }))
  await expect(returns).toContainText('Wrong size')
  await expect(main).toContainText(total(50))
  await expect(main).toContainText(t('purchases.returns.refunded', { refund: money(20) }))
  await expect(main).toContainText(t('purchases.returns.each_other', { count: 3, price: money(10) }))
  await expectFitsOnPhone(page)
  await page.goto(article)
  await expect(page.locator('input[name=quantity]')).toHaveValue('4')
  await expect(card(page)).toContainText(t('purchases.returns.some_other', { count: 2 }))
  await expect(card(page)).toContainText(t('purchases.card.pieces_other', { count: 3, price: money(10) }))
  await expectFitsOnPhone(page)

  // The rest goes back too. Then there is nothing left to return.
  await card(page).getByRole('link', { name: 'Corner Shop' }).click()
  await giveBack.click()
  await expect(quantity).toHaveValue('3')
  await dialog.getByRole('checkbox').uncheck()
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  await expect(giveBack).toHaveCount(0)
  await expect(returns.getByRole('listitem')).toHaveCount(2)

  page.once('dialog', (question) => {
    expect(question.message()).toBe(t('purchases.returns.deleteConfirmStock_other', { count: 2 }))
    void question.accept()
  })
  await returns.getByRole('button').first().click()
  await expect(returns.getByRole('listitem')).toHaveCount(1)
  await expect(giveBack).toBeVisible()

  // Undoing offers what is still there from this purchase: all five.
  await button(page, 'purchases.undo').click()
  await expect(dialog).toContainText(t('purchases.remove.withPieces_other', { count: 5 }))
  await dialog.getByRole('radio').last().check()
  await dialog.getByRole('button', { name: t('purchases.undo'), exact: true }).click()
  await expect(main.getByRole('status')).toContainText(t('purchases.undone'))
  await page.goto(article)
  await expect(page.locator('input[name=quantity]')).toHaveValue('1')
})
