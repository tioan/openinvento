import { expect, test, type Page } from '@playwright/test'
import { has, hasText, t } from '../support.ts'
import { Fixtures, selectedInventory } from './api.ts'
import { answerQuestions, button, createArticle as createPlainArticle, expectFitsOnPhone, expectNoSidewaysScrolling, fieldInput, look } from './helpers.ts'

test.skip(!has('src/components/inventory/articles/article-pieces.tsx'), 'no pieces')

const card = (page: Page) => page.locator('section[aria-labelledby=article-pieces-heading]')
const row = (page: Page, number: string) => card(page).getByRole('listitem').filter({ hasText: number })
const quantity = (page: Page) => page.locator('input[name=quantity]')
const numberField = (page: Page) => page.getByRole('dialog').getByRole('textbox', { name: t('articles.pieces.serialNumber'), exact: true })
const inDialog = (page: Page, key: string, values?: Record<string, string | number>) =>
  page.getByRole('dialog').getByRole('button', { name: t(key, values), exact: true })

/** An article in the category electronics, which has a field for the serial number. Returns the path of its page. */
async function createArticle(page: Page, name: string, pieces: number, serialNumber = '') {
  await createPlainArticle(page, name, pieces)
  const path = new URL(page.url()).pathname
  await page.locator('select[name=category]').selectOption({ label: t('inventory.categories.electronics') })
  await fieldInput(page, 'serial_number').fill(serialNumber)
  await save(page)
  await page.goto(path)
  await expect(quantity(page)).toHaveValue(String(pieces))
  return path
}

async function save(page: Page) {
  await page.locator('button[form=article-details-form]').click()
  await expect(page).toHaveURL(/\/app\/areas\/[0-9a-f-]+$/)
}

/** Like a keyboard scanner: the number, then Enter, without waiting for the answer. */
async function scan(page: Page, ...numbers: string[]) {
  await expect(numberField(page)).toBeFocused()
  for (const number of numbers) {
    await page.keyboard.type(number)
    await page.keyboard.press('Enter')
  }
}

test('record serial numbers, starting with the one in the field', async ({ page }) => {
  const path = await createArticle(page, 'Two-way radio', 3, 'RADIO-1')
  await expect(card(page)).toHaveCount(0)
  await button(page, 'articles.pieces.record').click()
  await expect(page.getByRole('dialog')).toContainText('RADIO-1')
  await expectFitsOnPhone(page)
  await inDialog(page, 'articles.pieces.takeFieldConfirm').click()
  await numberField(page).focus()
  await scan(page, 'RADIO-2', 'radio-2', 'RADIO-3')
  await expect(page.getByRole('dialog')).toContainText(t('articles.pieces.recorded', { recorded: 3, quantity: 3 }))
  await expect(page.getByRole('dialog').getByRole('listitem')).toHaveText(['RADIO-3', 'RADIO-2', 'RADIO-1'])

  // One more than there are in stock.
  await scan(page, 'RADIO-4')
  await expect(page.getByRole('dialog').getByRole('alert')).toContainText('RADIO-4')
  await expectFitsOnPhone(page)
  await inDialog(page, 'articles.pieces.raiseStock', { quantity: 4 }).click()
  await expect(page.getByRole('dialog')).toContainText(t('articles.pieces.recorded', { recorded: 4, quantity: 4 }))
  await inDialog(page, 'articles.pieces.done').click()

  await expect(quantity(page)).toHaveValue('4')
  await expect(fieldInput(page, 'serial_number')).toHaveCount(0)
  await expect(card(page).getByRole('listitem')).toHaveCount(4)
  await expectFitsOnPhone(page)

  // Saving the form keeps the new quantity and doesn't send the old number.
  await save(page)
  await page.goto(path)
  await expect(quantity(page)).toHaveValue('4')
  await expect(card(page).getByRole('listitem')).toHaveCount(4)
})

test('a corrected number in the field is taken over without saving first', async ({ page }) => {
  await createArticle(page, 'Clamp meter', 1, 'CLAMP-WRONG')
  await fieldInput(page, 'serial_number').fill('CLAMP-1')
  await button(page, 'articles.pieces.record').click()
  await inDialog(page, 'articles.pieces.takeFieldConfirm').click()
  await inDialog(page, 'articles.pieces.done').click()
  await expect(card(page).getByRole('listitem')).toHaveCount(1)
  await expect(row(page, 'CLAMP-1')).toBeVisible()
})

test('a number in the global field survives an empty field of the category with the same key', async ({ page }) => {
  await createArticle(page, 'Spectrum analyzer', 2)
  const fixtures = new Fixtures(page, (await selectedInventory(page)).uuid)
  try {
    await fixtures.create('category-fields', { label: 'serial_number', field_type: 'text', category: null })
    await page.reload()
    await button(page, 'articles.page.addGlobalField', { field: t('inventory.fields.serial_number') }).click()
    await fieldInput(page, 'serial_number').last().fill('GLOBAL-1')
    const path = new URL(page.url()).pathname
    await save(page)
    await page.goto(path)
    await expect(fieldInput(page, 'serial_number').first()).toHaveValue('')
    await button(page, 'articles.pieces.record').click()
    await expect(page.getByRole('dialog')).toContainText('GLOBAL-1')
    await inDialog(page, 'articles.pieces.takeFieldConfirm').click()
    await expect(page.getByRole('dialog').getByRole('listitem')).toHaveText(['GLOBAL-1'])
  } finally {
    await fixtures.remove()
  }
})

test('the stored number survives a category that is selected but not saved', async ({ page }) => {
  const path = await createArticle(page, 'Function generator', 2, 'KEEP-1')
  await page.locator('select[name=category]').selectOption('')
  await expect(fieldInput(page, 'serial_number')).toHaveCount(0)
  await button(page, 'articles.pieces.record').click()
  await expect(page.getByRole('dialog')).toContainText('KEEP-1')
  await inDialog(page, 'articles.pieces.done').click()
  await page.goto(path)
  await expect(fieldInput(page, 'serial_number')).toHaveValue('KEEP-1')

  await page.locator('select[name=category]').selectOption('')
  await button(page, 'articles.pieces.record').click()
  await inDialog(page, 'articles.pieces.takeFieldConfirm').click()
  await expect(page.getByRole('dialog').getByRole('listitem')).toHaveText(['KEEP-1'])
})

test('numbers scanned while a question is open are not lost', async ({ page }) => {
  await createArticle(page, 'Walkie-talkie', 1)
  await quantity(page).fill('10')
  await button(page, 'articles.pieces.record').click()
  await expect(page.getByRole('dialog')).toContainText(t('articles.pieces.unsavedQuantity', { quantity: 1, unsaved: 10 }))
  await scan(page, 'TALK-1', 'TALK-2', 'TALK-3', 'TALK-4', 'TALK-5')
  const question = page.getByRole('dialog').getByRole('alert')
  await expect(question).toContainText('TALK-2, TALK-3, TALK-4, TALK-5')
  await expectFitsOnPhone(page)
  await inDialog(page, 'articles.pieces.raiseStock', { quantity: 5 }).click()
  await expect(page.getByRole('dialog').getByRole('listitem')).toHaveCount(5)
  await expect(question).toHaveCount(0)
  await expect(numberField(page)).toBeFocused()
  await inDialog(page, 'articles.pieces.done').click()
  // What was typed into the form before is still there.
  await expect(quantity(page)).toHaveValue('10')
  await expect(card(page)).toContainText(t('articles.pieces.recorded', { recorded: 5, quantity: 5 }))

  for (const piece of ['TALK-1', 'TALK-2']) {
    await button(page, 'articles.pieces.goneLabel', { piece }).click()
    await inDialog(page, 'articles.pieces.gone').click()
    await expect(page.getByRole('dialog')).toHaveCount(0)
  }
  await button(page, 'articles.pieces.record').click()
  await scan(page, 'TALK-1', 'TALK-2')
  await expect(question).toHaveCount(2)
  await question.filter({ hasText: 'TALK-1' }).getByRole('button', { name: t('articles.pieces.back'), exact: true }).click()
  await expect(question).toHaveCount(1)
  await expect(question).toContainText('TALK-2')
  await expect(page.getByRole('dialog').getByRole('listitem')).toHaveText(['TALK-1'])
})

test('a piece without a number, editing and deleting', async ({ page }) => {
  await createArticle(page, 'Label maker', 2)
  await button(page, 'articles.pieces.record').click()
  await page.getByRole('dialog').getByText(t('articles.pieces.withoutNumber')).click()
  await page.getByRole('dialog').getByRole('textbox', { name: t('articles.pieces.note'), exact: true }).fill('red tape')
  await page.keyboard.press('Enter')
  await expect(page.getByRole('dialog').getByRole('listitem')).toHaveText(['red tape'])
  await inDialog(page, 'articles.pieces.done').click()

  await button(page, 'articles.pieces.edit', { piece: 'red tape' }).click()
  await numberField(page).fill('LABEL-1')
  await expectFitsOnPhone(page)
  await inDialog(page, 'articles.pieces.save').click()
  await expect(row(page, 'LABEL-1')).toContainText('red tape')

  await answerQuestions(page)
  await button(page, 'articles.pieces.delete', { piece: 'LABEL-1' }).click()
  await look(page, 'question-piece')
  await expect(card(page)).toHaveCount(0)
  await expect(quantity(page)).toHaveValue('2')
  await expect(fieldInput(page, 'serial_number')).toHaveValue('')
})

test('a piece is gone and comes back', async ({ page }) => {
  await createArticle(page, 'Bench supply', 2)
  await button(page, 'articles.pieces.record').click()
  await scan(page, 'BENCH-1', 'BENCH-2')
  await expect(page.getByRole('dialog').getByRole('listitem')).toHaveCount(2)
  await inDialog(page, 'articles.pieces.done').click()

  await button(page, 'articles.pieces.goneLabel', { piece: 'BENCH-1' }).click()
  await expect(page.getByRole('dialog').getByRole('checkbox', { name: t('articles.pieces.lowerToo', { quantity: 1 }) })).toBeChecked()
  await expectFitsOnPhone(page)
  await inDialog(page, 'articles.pieces.gone').click()
  await expect(quantity(page)).toHaveValue('1')
  await expect(card(page)).toContainText(t('articles.pieces.recorded', { recorded: 1, quantity: 1 }))

  // A scan of the gone piece offers to put it back.
  await button(page, 'articles.pieces.record').click()
  await scan(page, 'bench-1')
  await expect(page.getByRole('dialog').getByRole('alert')).toContainText(t('articles.pieces.stockRises', { quantity: 2 }))
  await inDialog(page, 'articles.pieces.back').click()
  await expect(page.getByRole('dialog').getByRole('alert')).toHaveCount(0)
  await inDialog(page, 'articles.pieces.done').click()
  await expect(quantity(page)).toHaveValue('2')
  await expect(card(page).locator('details')).toHaveCount(0)
})

test('lowering the quantity asks which piece is gone', async ({ page }) => {
  const path = await createArticle(page, 'Soldering iron', 4)
  await button(page, 'articles.pieces.record').click()
  await scan(page, 'IRON-1', 'IRON-2')
  await expect(page.getByRole('dialog').getByRole('listitem')).toHaveCount(2)
  await inDialog(page, 'articles.pieces.done').click()

  await quantity(page).fill('2')
  await page.locator('button[form=article-details-form]').click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('checkbox')).toHaveCount(4)
  await expectFitsOnPhone(page)
  await expect(inDialog(page, 'articles.pieces.save')).toBeDisabled()
  await dialog.getByRole('checkbox', { name: 'IRON-2' }).check()
  await dialog.getByRole('checkbox', { name: t('articles.pieces.unrecordedChoice') }).first().check()
  await expect(dialog.getByRole('checkbox', { name: 'IRON-1' })).toBeDisabled()
  await inDialog(page, 'articles.pieces.save').click()
  await expect(page).toHaveURL(/\/app\/areas\/[0-9a-f-]+$/)

  await page.goto(path)
  await expect(quantity(page)).toHaveValue('2')
  await expect(card(page)).toContainText(t('articles.pieces.recorded', { recorded: 1, quantity: 2 }))
  await card(page).locator('summary').click()
  await expect(card(page).locator('details').getByRole('listitem')).toContainText('IRON-2')

  // Skipping the question leaves it to the card.
  await quantity(page).fill('0')
  await page.locator('button[form=article-details-form]').click()
  await inDialog(page, 'articles.pieces.skip').click()
  await expect(page).toHaveURL(/\/app\/areas\/[0-9a-f-]+$/)
  await page.goto(path)
  await expect(card(page).getByRole('status')).toBeVisible()
  await button(page, 'articles.pieces.goneLabel', { piece: 'IRON-1' }).click()
  await inDialog(page, 'articles.pieces.gone').click()
  await expect(card(page).getByRole('status')).toHaveCount(0)
  await expect(quantity(page)).toHaveValue('0')
})

test('search and scan open the article and mark the piece', async ({ page }) => {
  const path = await createArticle(page, 'Oscilloscope', 2)
  await button(page, 'articles.pieces.record').click()
  await scan(page, 'SCOPE-1', 'SCOPE-2')
  await expect(page.getByRole('dialog').getByRole('listitem')).toHaveCount(2)
  await inDialog(page, 'articles.pieces.done').click()
  await button(page, 'articles.pieces.goneLabel', { piece: 'SCOPE-2' }).click()
  await inDialog(page, 'articles.pieces.gone').click()
  await expect(quantity(page)).toHaveValue('1')
  await createArticle(page, 'Oscilloscope probe', 1, 'SCOPE-2')

  await page.goto('/app/search')
  await page.locator('main form input').fill('scope-1')
  await page.locator('main form button[type=submit]').click()
  await expect(page.getByText(t('search.serialNumbers', { numbers: 'SCOPE-1' }))).toBeVisible()
  await expectFitsOnPhone(page)
  await page.getByRole('heading', { name: 'Oscilloscope', exact: true }).click()
  await expect(page).toHaveURL(new RegExp(`${path}\\?piece=`))
  await expect(card(page).locator('[aria-current=true]')).toContainText('SCOPE-1')

  // Two articles have this number: the piece that is gone and the field of the other article.
  await page.goto('/app/codemanagement')
  await page.getByRole('button', { name: t('manageCodes.useExternalBarcodeScanner') }).click()
  await page.getByRole('dialog').getByRole('textbox').fill('SCOPE-2')
  await page.keyboard.press('Enter')
  const matches = page.getByRole('dialog').getByRole('listitem')
  await expect(matches).toHaveCount(2)
  await expectFitsOnPhone(page)
  await matches.filter({ hasText: t('articles.pieces.noLongerInStock') }).getByRole('button').click()
  // Since the actions after a scan, a sheet asks first.
  if (hasText('scanActions.open')) await inDialog(page, 'scanActions.open').click()
  await expect(card(page).locator('details [aria-current=true]')).toContainText('SCOPE-2')
  await expect(card(page).locator('details [aria-current=true]')).toBeVisible()
})

test('the same number in another article is a hint with a link', async ({ page }) => {
  const twin = 'Multimeter in the workshop'
  await createArticle(page, twin, 1)
  await button(page, 'articles.pieces.record').click()
  await scan(page, `METER-${'0'.repeat(80)}`)
  await expect(page.getByRole('dialog').getByRole('listitem')).toHaveCount(1)
  await inDialog(page, 'articles.pieces.done').click()
  await createArticle(page, 'Multimeter', 1)
  await button(page, 'articles.pieces.record').click()
  await scan(page, `METER-${'0'.repeat(80)}`)
  await expect(page.getByRole('dialog').getByRole('listitem')).toHaveCount(1)
  await expectFitsOnPhone(page)
  await inDialog(page, 'articles.pieces.done').click()
  await page.setViewportSize({ width: 390, height: 844 })
  await expectNoSidewaysScrolling(page)
  await card(page).getByRole('link', { name: twin }).click()
  // The form shows the other article, not the values of the one before.
  await expect(page.locator('input[name=name]')).toHaveValue(twin)
})
