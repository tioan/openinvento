import { expect, test, type Locator, type Page } from '@playwright/test'
import { day, has, hasText, locale, t } from '../support.ts'
import { button, createArticle, expectFitsOnPhone } from './helpers.ts'
import { card, field, line, openPurchases, price } from './purchases.ts'

test.skip(!has('modules/purchases/PiecesEditor.tsx'), 'no pieces in purchases')

const quantity = (page: Page) => page.locator('input[name=quantity]')
const pieces = (page: Page) => page.locator('section[aria-labelledby=article-pieces-heading]')
const numberField = (part: Locator) => part.getByRole('textbox', { name: t('articles.pieces.serialNumber'), exact: true })
const until = (date: string) => t('purchases.warranty.until', {
  date: new Intl.DateTimeFormat(locale.slice(0, 2), { dateStyle: 'medium', timeZone: 'UTC' }).format(new Date(`${date}T00:00:00Z`)),
})
const save = async (dialog: Locator) => {
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
}

/** Opens the serial numbers of a line. */
const openNumbers = (part: Locator) => part.getByText(t('purchases.pieces.optional'), { exact: true }).click()

/** Like a keyboard scanner: Enter after each number must not send the form. */
async function scan(part: Locator, ...numbers: string[]) {
  await numberField(part).focus()
  for (const number of numbers) {
    await part.page().keyboard.type(number)
    await part.page().keyboard.press('Enter')
  }
}

async function recordFromCard(page: Page, kind: string, amount: string) {
  await card(page).getByRole('button', { name: t('purchases.record') }).click()
  const dialog = page.getByRole('dialog')
  await field(dialog, 'purchases.fields.shop').fill('Example Radio Shop')
  await field(dialog, 'purchases.line.kind').selectOption(kind)
  await field(dialog, 'purchases.line.quantity').fill(amount)
  await price(line(dialog, 1)).fill('60')
  await openNumbers(dialog)
  return dialog
}

test('serial numbers and warranty from recording to returning and undoing', async ({ page }) => {
  const name = `Radio ${Date.now()}`
  await openPurchases(page)
  await createArticle(page, name, 1)
  const article = page.url()
  let dialog = await recordFromCard(page, 'stock', '3')
  await field(dialog, 'purchases.fields.date').fill('2030-01-31')
  await dialog.getByRole('spinbutton', { name: t('purchases.warranty.label') }).fill('25')
  await expect(dialog).toContainText(until('2032-02-29'))
  await scan(dialog, 'EX-1', 'ex-1', 'EX-2')
  await expect(dialog).toContainText(t('purchases.pieces.count', { count: 2, max: 3 }))
  await dialog.getByText(t('articles.pieces.withoutNumber'), { exact: true }).click()
  await dialog.getByRole('textbox', { name: t('articles.pieces.note'), exact: true }).fill('Blue sticker')
  await page.keyboard.press('Enter')
  await expect(dialog).toContainText(t('purchases.pieces.count', { count: 3, max: 3 }))
  await expect(numberField(dialog)).toHaveCount(0)
  await dialog.getByText(t('purchases.warranty.own'), { exact: true }).last().click()
  await dialog.getByLabel(t('purchases.warranty.of', { piece: 'Blue sticker' })).fill('2031-05-05')
  await expectFitsOnPhone(page)
  await save(dialog)

  // The open page knows the new pieces and quantity, and saving it keeps both.
  await expect(quantity(page)).toHaveValue('4')
  await expect(pieces(page).getByRole('listitem')).toHaveCount(3)
  await expect(pieces(page)).not.toContainText('2032')
  await expect(card(page)).toContainText(until('2032-02-29'))
  await expect(card(page)).toContainText(`Blue sticker · ${until('2031-05-05')}`)
  await expectFitsOnPhone(page)
  await page.locator('button[form=article-details-form]').click()
  await expect(page).toHaveURL(/\/app\/areas\/[0-9a-f-]+$/)
  await page.goto(article)
  await expect(quantity(page)).toHaveValue('4')
  await expect(pieces(page).getByRole('listitem')).toHaveCount(3)

  await card(page).getByRole('link', { name: 'Example Radio Shop' }).click()
  const main = page.getByRole('main')
  const numbers = main.getByRole('list', { name: t('purchases.pieces.ofArticle', { name }) })
  await expect(numbers.getByRole('listitem')).toHaveCount(3)
  await expect(main).toContainText(until('2032-02-29'))
  dialog = page.getByRole('dialog')
  await numbers.getByRole('button', { name: t('purchases.warranty.of', { piece: 'EX-2' }) }).click()
  await dialog.locator('input[type=date]').fill('2033-03-03')
  await expectFitsOnPhone(page)
  await save(dialog)
  await expect(numbers.getByRole('listitem').filter({ hasText: 'EX-2' })).toContainText(until('2033-03-03'))
  await expectFitsOnPhone(page)

  // All three are suggested as long as all go back. For one of them the member has to say which.
  await main.getByRole('button', { name: t('purchases.returns.addName', { name }) }).click()
  const box = (piece: string) => dialog.getByRole('checkbox', { name: piece })
  await expect(box('EX-1')).toBeChecked()
  await dialog.getByRole('spinbutton').first().fill('1')
  await expect(box('EX-1')).not.toBeChecked()
  await box('EX-1').check()
  await box('EX-2').check()
  await expect(box('EX-1')).not.toBeChecked()
  await expectFitsOnPhone(page)
  await save(dialog)
  await expect(main.getByRole('list', { name: t('purchases.returns.of', { name }) })).toContainText('EX-2')
  await expect(numbers.getByRole('listitem').filter({ hasText: 'EX-2' })).toContainText(t('purchases.pieces.returned'))

  // Undoing suggests the two that are left.
  await button(page, 'purchases.undo').click()
  await dialog.getByRole('radio').last().check()
  await expect(box('EX-1')).toBeChecked()
  await expect(box('Blue sticker')).toBeChecked()
  await expect(box('EX-2')).toHaveCount(0)
  await expectFitsOnPhone(page)
  await dialog.getByRole('button', { name: t('purchases.undo'), exact: true }).click()
  await expect(main.getByRole('status')).toContainText(t('purchases.undone'))
  await page.goto(article)
  await expect(quantity(page)).toHaveValue('1')
  await expect(pieces(page)).toContainText(t('articles.pieces.goneList_other', { count: 3 }))
})

test('serial numbers of an old purchase, during recording and later', async ({ page }) => {
  const name = `Meter ${Date.now()}`
  await openPurchases(page)
  await createArticle(page, name, 3)
  await page.locator('select[name=category]').selectOption({ label: t('inventory.categories.electronics') })
  const article = page.url()
  await page.locator('input[name=custom_serial_number]').fill('FIELD-1')
  await page.locator('input[name=custom_warranty_months]').fill('24')
  await page.locator('button[form=article-details-form]').click()
  await expect(page).toHaveURL(/\/app\/areas\/[0-9a-f-]+$/)
  await page.goto(article)

  const dialog = await recordFromCard(page, 'document', '2')
  // The warranty comes from the article. Without a date it isn't saved, and the form says so.
  await expect(dialog.getByRole('spinbutton', { name: t('purchases.warranty.label') })).toHaveValue('24')
  await expect(dialog).toContainText(t('purchases.warranty.needsDate'))
  await field(dialog, 'purchases.fields.date').fill('2030-03-01')
  await expect(dialog).toContainText(until('2032-03-01'))
  await expect(dialog).toContainText(t('purchases.pieces.takesField', { number: 'FIELD-1' }))
  await scan(dialog, 'NEW-1')
  await expectFitsOnPhone(page)
  await save(dialog)
  await expect(quantity(page)).toHaveValue('3')
  await expect(pieces(page).getByRole('listitem')).toHaveCount(2)
  await expect(page.locator('input[name=custom_serial_number]')).toHaveCount(0)
  await expect(card(page)).toContainText('NEW-1')
  await expect(card(page)).not.toContainText('FIELD-1')

  // The other one is added later, from the pieces that are recorded.
  await card(page).getByRole('link', { name: 'Example Radio Shop' }).click()
  const main = page.getByRole('main')
  const later = main.getByRole('button', { name: t('purchases.pieces.ofArticle', { name }) })
  await later.click()
  await dialog.getByRole('button', { name: 'FIELD-1' }).click()
  await expectFitsOnPhone(page)
  await save(dialog)
  const numbers = main.getByRole('list', { name: t('purchases.pieces.ofArticle', { name }) })
  await expect(numbers.getByRole('listitem')).toHaveCount(2)
  await expect(later).toHaveCount(0)
  page.once('dialog', (question) => void question.accept())
  await numbers.getByRole('button', { name: t('purchases.pieces.unlink', { piece: 'NEW-1' }) }).click()
  await expect(numbers.getByRole('listitem')).toHaveCount(1)
  await expect(later).toBeVisible()

  // Correcting the purchase can change the warranty of the line.
  await button(page, 'purchases.edit').click()
  await main.getByText(t('purchases.warranty.title'), { exact: true }).click()
  await main.locator('form details input[type=date]').fill('2035-05-05')
  await expectFitsOnPhone(page)
  await button(page, 'purchases.save').click()
  await expect(main).toContainText(until('2035-05-05'))
})

test('a piece that was gone is bought back', async ({ page }) => {
  const name = `Lamp ${Date.now()}`
  await openPurchases(page)
  await createArticle(page, name, 1)
  let dialog = await recordFromCard(page, 'document', '1')
  await field(dialog, 'purchases.fields.date').fill(day(-30))
  await scan(dialog, 'LAMP-1')
  await save(dialog)
  await pieces(page).getByRole('button', { name: t('articles.pieces.goneLabel', { piece: 'LAMP-1' }) }).click()
  await page.getByRole('dialog').locator('button[type=submit]').click()
  await expect(quantity(page)).toHaveValue('0')

  dialog = await recordFromCard(page, 'stock', '1')
  await field(dialog, 'purchases.fields.date').fill(day(0))
  await scan(dialog, 'lamp-1')
  await expect(dialog).toContainText(t('purchases.pieces.comesBack'))
  await expectFitsOnPhone(page)
  await save(dialog)
  await expect(quantity(page)).toHaveValue('1')
  await expect(pieces(page)).toContainText(t('articles.pieces.recorded', { recorded: 1, quantity: 1 }))
  // Only the latest purchase shows it.
  await expect(card(page).getByText('LAMP-1')).toHaveCount(1)
})

test('the form shows the quantity of the latest purchase', async ({ page }) => {
  await openPurchases(page)
  await createArticle(page, `Relay ${Date.now()}`, 1)
  const isPieces = (url: URL) => /\/pieces\/$/.test(url.pathname)
  const buyOne = async () => save(await recordFromCard(page, 'stock', '1'))

  let loaded = page.waitForResponse((response) => isPieces(new URL(response.url())))
  await buyOne()
  await (await loaded).finished()
  await expect(quantity(page)).toHaveValue('2')
  loaded = page.waitForResponse((response) => isPieces(new URL(response.url())))
  await buyOne()
  await (await loaded).finished()
  await expect(quantity(page)).toHaveValue('3')

  // An answer that arrives after a later one is old.
  let release = () => {}
  const released = new Promise<void>((resolve) => { release = resolve })
  await page.route(isPieces, async (route) => {
    const response = await route.fetch()
    await released
    await route.fulfill({ response })
  }, { times: 1 })
  const slow = page.waitForRequest((request) => isPieces(new URL(request.url())))
  await buyOne()
  const overtaken = (await slow).response()
  await expect(quantity(page)).toHaveValue('4')
  loaded = page.waitForResponse((response) => isPieces(new URL(response.url())))
  await buyOne()
  await (await loaded).finished()
  await expect(quantity(page)).toHaveValue('5')
  release()
  await (await overtaken)?.finished()
  await page.evaluate(() => new Promise((resolve) => setTimeout(resolve, 200)))
  await expect(quantity(page)).toHaveValue('5')
})

test('a serial number that is typed but not added is not lost', async ({ page }) => {
  test.skip(!hasText('purchases.errors.pieceNotAdded'), 'the form does not notice it')
  const name = `Scanner ${Date.now()}`
  await openPurchases(page)
  await createArticle(page, name, 2)
  let dialog = await recordFromCard(page, 'document', '2')
  const submit = () => dialog.locator('button[type=submit]').click()
  await numberField(dialog).fill(' SC-1 ')
  await submit()
  await expect(dialog.getByRole('alert')).toHaveText(t('purchases.errors.pieceNotAddedInLine', { line: 1, typed: 'SC-1' }))
  await expectFitsOnPhone(page)
  await dialog.getByRole('button', { name: t('articles.pieces.add'), exact: true }).first().click()
  await expect(dialog).toContainText(t('purchases.pieces.count', { count: 1, max: 2 }))

  // A note counts too, and with an empty field the form is saved.
  await dialog.getByText(t('articles.pieces.withoutNumber'), { exact: true }).click()
  const note = dialog.getByRole('textbox', { name: t('articles.pieces.note'), exact: true })
  await note.fill('Red dot')
  await submit()
  await expect(dialog.getByRole('alert')).toContainText('Red dot')
  await note.fill('')
  await save(dialog)
  await expect(pieces(page).getByRole('listitem')).toHaveCount(1)
  await expect(pieces(page)).toContainText('SC-1')

  // The same when the other one is added later.
  await card(page).getByRole('link', { name: 'Example Radio Shop' }).click()
  await page.getByRole('main').getByRole('button', { name: t('purchases.pieces.ofArticle', { name }) }).click()
  dialog = page.getByRole('dialog')
  await numberField(dialog).fill('SC-2')
  await submit()
  await expect(dialog.getByRole('alert')).toHaveText(t('purchases.errors.pieceNotAdded', { typed: 'SC-2' }))
  await expectFitsOnPhone(page)
  await numberField(dialog).press('Enter')
  await save(dialog)
  await expect(page.getByRole('main').getByRole('list', { name: t('purchases.pieces.ofArticle', { name }) }).getByRole('listitem')).toHaveCount(2)
})
