import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { button, expectFitsOnBoth, expectNoSidewaysScrolling, look, openAsVisitor, pickEntry, publish, runSelectionAction } from './helpers.ts'

test.skip(!has('modules/loans/LendableCard.tsx'), 'articles and boxes can not be locked for lending')

const names = ['Drill', 'Saw', 'Vice', 'Ladder']

// E2E_DARK=1 runs the pages in dark mode, to look at them.
const colorScheme = process.env.E2E_DARK ? 'dark' : 'light'
test.use({ colorScheme })

let fixtures: Fixtures
let id: string
test.beforeEach(async ({ page }) => {
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  fixtures = new Fixtures(page, (await selectedInventory(page)).uuid)
  id = String(Date.now())
})
// Loans, reservations and locks of an entry go with it.
test.afterEach(() => fixtures.remove())

const named = (name: string) => `${name} ${id}`
const checkbox = (page: Page, name: string) => page.getByRole('checkbox', { name: named(name), exact: true })
const askButton = (visitor: Page, name: string) =>
  visitor.getByRole('button', { name: t('collections.requests.askFor', { name: named(name) }), exact: true })

/** The entries that visitors see a button for, out of all of them. */
async function expectAskable(visitor: Page, askable: string[]) {
  await expect(visitor.getByText(named('Ladder'), { exact: true }).first()).toBeVisible()
  for (const name of names) await expect(askButton(visitor, name)).toHaveCount(askable.includes(name) ? 1 : 0)
}

test('several entries of a collection are locked and unlocked at once', async ({ page, browser }) => {
  test.slow()
  const entries: string[] = []
  for (const name of names) entries.push(await fixtures.entry(named(name)))
  const collection = await fixtures.create('collections', { name: `Workshop ${id}`, description: '' })
  await call(page, 'POST', `/api/collections/${collection}/entries/`, { entries })
  await page.goto(`/app/collections/${collection}`)
  const link = await publish(page)
  await page.locator('[id^=collection-requests-]').first().click()
  await expect(page.locator('[id^=collection-requests-][id$=-members]')).toBeVisible()
  const visitor = await openAsVisitor(browser, link)
  await visitor.emulateMedia({ colorScheme })
  await expectAskable(visitor, names)

  await button(page, 'inventory.selection.start').click()
  for (const name of ['Drill', 'Saw', 'Vice']) await checkbox(page, name).click()
  await runSelectionAction(page, t('loans.lendable.turnOff.action'))
  const dialog = page.getByRole('dialog')
  await look(page, 'lending-off-dialog')
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  const marks = page.getByRole('main').getByText(t('loans.lendable.notLendable'), { exact: true })
  await expect(marks).toHaveCount(3)
  await expectFitsOnBoth(page)
  await look(page, 'collection-locked')

  // Exactly those three have no button.
  await visitor.reload()
  await expectAskable(visitor, ['Ladder'])
  await expectNoSidewaysScrolling(visitor)
  await look(visitor, 'public-locked')

  // The selection stays, so two are taken out of it and the third is unlocked again.
  for (const name of ['Saw', 'Vice']) await checkbox(page, name).click()
  await runSelectionAction(page, t('loans.lendable.turnOn.action'))
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  await expect(marks).toHaveCount(2)
  await visitor.reload()
  await expectAskable(visitor, ['Drill', 'Ladder'])
})

test('an article is locked on its page: no loan, neither by the form nor after a scan', async ({ page }) => {
  const drill = await fixtures.entry(named('Drill'))
  const { identifier } = await call(page, 'GET', `/api/entries/${drill}/`)
  await page.goto(`/app/articles/${drill}`)
  const lendable = page.getByRole('switch', { name: t('loans.lendable.label') })
  await expect(lendable).toBeChecked()
  await lendable.click()
  await expect(lendable).not.toBeChecked()
  await expect(page.getByText(t('loans.lendable.off'))).toBeVisible()
  await page.reload()
  await expect(lendable).not.toBeChecked()
  await lendable.scrollIntoViewIfNeeded()
  await expectFitsOnBoth(page)
  await look(page, 'article-locked')

  await page.goto('/app/loans')
  await pickEntry(page, named('Drill'))
  await page.locator('main form button[type=submit]').click()
  await expect(page.getByRole('alert').filter({ hasText: named('Drill') })).toBeVisible()
  await look(page, 'loan-refused')
  expect((await call(page, 'GET', '/api/loans/')).filter((loan: { entry: string }) => loan.entry === drill)).toHaveLength(0)

  await page.goto('/app/codemanagement')
  await button(page, 'manageCodes.useExternalBarcodeScanner').click()
  await expect(page.getByRole('textbox', { name: t('barcodeInput.label') })).toBeFocused()
  await page.keyboard.type(identifier)
  await page.keyboard.press('Enter')
  const actions = page.getByRole('group', { name: t('loans.title'), exact: true })
  await expect(actions).toContainText(t('loans.lendable.notLendable'))
  await expect(actions.getByRole('button', { name: t('loans.scan.lend'), exact: true })).toBeDisabled()
  await look(page, 'scan-locked')
})
