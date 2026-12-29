import { deflateSync } from 'node:zlib'
import { expect, test, type Page } from '@playwright/test'
import { has, hasText, t } from '../support.ts'
import { button, expectFitsOnPhone, loanSettings, look, pickEntry } from './helpers.ts'

/** A PNG in one color, so the tests need no file. */
function picture(name: string, size = 60) {
  const chunk = (type: string, data: Buffer) => {
    const body = Buffer.concat([Buffer.from(type), data])
    let crc = ~0
    for (const byte of body) {
      crc ^= byte
      for (let bit = 0; bit < 8; bit++) crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0)
    }
    const length = Buffer.alloc(4)
    length.writeUInt32BE(data.length)
    const sum = Buffer.alloc(4)
    sum.writeUInt32BE(~crc >>> 0)
    return Buffer.concat([length, body, sum])
  }
  const header = Buffer.alloc(13)
  header.writeUInt32BE(size, 0)
  header.writeUInt32BE(size, 4)
  header.set([8, 2], 8) // 8 bits, RGB
  const row = Buffer.concat([Buffer.from([0]), Buffer.alloc(size * 3, 120)])
  const buffer = Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk('IHDR', header), chunk('IDAT', deflateSync(Buffer.concat(Array(size).fill(row)))), chunk('IEND', Buffer.alloc(0)),
  ])
  return { name, mimeType: 'image/png', buffer }
}

async function lend(page: Page, entry: string) {
  await page.goto('/app/loans')
  await pickEntry(page, entry)
  await page.locator('main form button[type=submit]').click()
  await expect(button(page, 'loans.returnNote.returnWith', { name: entry })).toBeVisible()
}

/** The switch only moves once the setting is stored. */
async function setAsking(page: Page, on: boolean) {
  await page.goto(loanSettings)
  const asking = page.getByRole('switch', { name: t('loans.settings.askOnReturn') })
  if (await asking.isChecked() !== on) await asking.click()
  await expect(asking).toBeChecked({ checked: on })
}

test('the reminders are kept per inventory', async ({ page }) => {
  test.skip(!hasText('loans.settings.reminders'), 'no reminders')
  await page.goto(loanSettings)
  const days = page.getByRole('combobox', { name: t('loans.settings.reminders'), exact: true })
  await expect(days).toContainText(t('loans.settings.reminderDays_one', { count: 1 }))
  await look(page, 'loan-settings')
  for (const text of [t('loans.settings.reminderDays_other', { count: 7 }), t('loans.settings.remindersOff'), t('loans.settings.reminderDays_one', { count: 1 })]) {
    await days.click()
    await page.getByRole('option', { name: text, exact: true }).click()
    await expect(days).toBeEnabled()
    await page.reload()
    await expect(days).toContainText(text)
  }
  await expectFitsOnPhone(page)
})

test('something comes back with a note and photos, and both can be changed later', async ({ page }) => {
  test.skip(!has('modules/loans/ReturnNoteFields.tsx'), 'no return notes')
  const entry = 'Stapler'
  await lend(page, entry)
  const row = page.locator('div.border-b').filter({ hasText: entry }).filter({ hasText: t('loans.due') }).first()
  const dialog = page.getByRole('dialog')

  await button(page, 'loans.returnNote.returnWith', { name: entry }).click()
  await dialog.getByRole('textbox').fill('The spring is worn')
  await dialog.locator('input[type=file]').setInputFiles([picture('one.png'), picture('two.png')])
  await expect(dialog.getByRole('img')).toHaveCount(2)
  await look(page, 'return-note')
  await expectFitsOnPhone(page)
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  await expect(row).toContainText('The spring is worn')
  await expect(row.getByRole('img')).toHaveCount(2)

  await page.reload()
  // Not only an address: the pictures load.
  await expect.poll(() => row.getByRole('img').evaluateAll((images) => images.map((image) => (image as HTMLImageElement).naturalWidth))).toEqual([60, 60])

  await button(page, 'loans.returnNote.editFor', { name: entry }).first().click()
  await dialog.getByRole('textbox').fill('The spring is replaced')
  await dialog.getByRole('button', { name: t('loans.returnNote.removePhoto', { name: entry }), exact: true }).first().click()
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  await page.reload()
  await expect(row).toContainText('The spring is replaced')
  await expect(row.getByRole('img')).toHaveCount(1)
  await expectFitsOnPhone(page)
})

test('returning takes one tap, unless the inventory asks every time', async ({ page }) => {
  test.skip(!has('modules/loans/ReturnNoteFields.tsx'), 'no return notes')
  const entry = 'Bicycle pump'
  const row = page.locator('div.border-b').filter({ hasText: entry }).first()
  const dialog = page.getByRole('dialog')
  await lend(page, entry)
  await row.getByRole('button', { name: t('loans.markReturned'), exact: true }).click()
  await expect(button(page, 'loans.returnNote.returnWith', { name: entry })).toHaveCount(0)
  await expect(dialog).toHaveCount(0)

  await setAsking(page, true)
  try {
    await lend(page, entry)
    await row.getByRole('button', { name: t('loans.markReturned'), exact: true }).click()
    await expect(dialog.getByRole('textbox')).toBeVisible()
    // Both are optional.
    await dialog.locator('button[type=submit]').click()
    await expect(dialog).toHaveCount(0)
    await expect(button(page, 'loans.returnNote.returnWith', { name: entry })).toHaveCount(0)
  } finally {
    await setAsking(page, false)
  }
})

test('confirming right after choosing a photo does not lose it', async ({ page }) => {
  test.skip(!has('modules/loans/ReturnNoteFields.tsx'), 'no return notes')
  const entry = 'Battery pack 18 V'
  const dialog = page.getByRole('dialog')
  await lend(page, entry)
  await button(page, 'loans.returnNote.returnWith', { name: entry }).click()
  await dialog.locator('input[type=file]').setInputFiles(picture('large.png', 2500))
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  await expect(page.locator('div.border-b').filter({ hasText: entry }).first().getByRole('img')).toHaveCount(1)
})
