import { expect, test, type Page } from '@playwright/test'
import { has, hasText, t } from '../support.ts'
import { answerQuestions, expectAsked, look, publicLinkField, salesSettings } from './helpers.ts'
import { addMember } from './members.ts'

test.skip(!has('modules/sales/SalesSettingsPage.tsx'), 'the sales settings are on the sales page')

const pageSwitch = (page: Page) => page.getByRole('switch', { name: t('sales.public.enable') })
const asks = hasText('sales.currencyQuestion.title')

test.afterEach(async ({ page }) => {
  // The page belongs to the inventory, so it would stay public for the next test.
  await page.goto(salesSettings)
  await expect(pageSwitch(page)).toBeVisible()
  if (await pageSwitch(page).isChecked()) await pageSwitch(page).click()
  await expect(publicLinkField(page)).toHaveCount(0)
})

test('the settings ask before the currency changes and before the page is passed on', async ({ page }) => {
  const member = `heir${Date.now()}`
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  await addMember(page, member)

  // Who makes the page public owns it, and only its owner can pass it on.
  await page.goto(salesSettings)
  await pageSwitch(page).click()
  await page.getByRole('dialog').getByRole('button', { name: t('sales.public.confirm'), exact: true }).click()
  await expect(publicLinkField(page)).toBeVisible()

  // The first currency is not asked about: there was none.
  const currency = page.locator('#sales-currency')
  if (!await currency.inputValue()) await currency.selectOption('EUR')
  await expect(currency).toHaveValue(/^[A-Z]{3}$/)
  const before = await currency.inputValue()
  const other = before === 'USD' ? 'EUR' : 'USD'
  const kept = await answerQuestions(page, { accept: false })
  await currency.selectOption(other)
  await look(page, 'question-currency')
  await expectAsked(page, kept)
  if (asks) {
    expect(kept[0]).toContain(t('sales.currencyQuestion.title'))
    expect(kept[0]).toContain(t('sales.currencyQuestion.text', { from: before, to: other }))
  }
  await expect(currency).toHaveValue(before)
  await page.reload()
  await expect(currency).toHaveValue(before)

  const passOn = page.getByRole('button', { name: t('sales.public.transferButton'), exact: true })
  await expect(passOn).toBeDisabled()
  await page.locator('#sales-new-owner').selectOption({ label: member })
  const stayed = await answerQuestions(page, { accept: false })
  await passOn.click()
  await look(page, 'question-pass-on')
  await expectAsked(page, stayed)
  if (asks) {
    expect(stayed[0]).toContain(t('sales.public.transferQuestion.title'))
    expect(stayed[0]).toContain(t('sales.public.transferQuestion.text', { name: member }))
    // The page is public, which the new owner takes over.
    expect(stayed[0]).toContain(t('sales.public.transferPublic'))
  }
  // Still the owner: only the owner sees this field.
  await page.reload()
  await expect(page.locator('#sales-new-owner')).toBeVisible()
})
