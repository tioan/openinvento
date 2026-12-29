import { expect, test } from '@playwright/test'
import { has, t } from '../support.ts'
import { call, Fixtures, selectedInventory, setLendingNotes } from './api.ts'
import { button, expectFitsOnPhone, noteField, pickEntry } from './helpers.ts'

test.skip(!has('src/components/notes.tsx'), 'no notes for visitors and for members')

let made: Fixtures
let stamp: number
test.beforeEach(async ({ page }) => {
  await page.goto('/app/dashboard')
  made = new Fixtures(page, (await selectedInventory(page)).uuid)
  stamp = Date.now()
})
test.afterEach(() => made.remove())

const line = (kind: 'visitors' | 'internal', text: string) => `${t(`notes.${kind}`)}: ${text}`

test('both notes about lending an entry are written on its page and read in the form to lend it', async ({ page }) => {
  const name = `Projector ${stamp}`
  const [forVisitors, internal] = [`Bring a deposit ${stamp}`, `The key is in the office ${stamp}`]
  await page.goto(`/app/articles/${await made.entry(name)}`)

  // The card only says that there is nothing, until someone wants to write.
  const card = page.locator('section[aria-labelledby^=loan-notes-]')
  await expect(card).toContainText(t('loans.lendingNotes.empty'))
  await expect(card.getByRole('textbox')).toHaveCount(0)
  await card.getByRole('button', { name: t('loans.lendingNotes.edit'), exact: true }).click()
  await noteField(card, 'visitors').fill(forVisitors)
  await noteField(card, 'internal').fill(internal)
  // Each field says who reads it.
  await expect(noteField(card, 'visitors')).toHaveAccessibleDescription(t('notes.visitorsHint'))
  await expect(noteField(card, 'internal')).toHaveAccessibleDescription(t('notes.internalHint'))
  await expectFitsOnPhone(page)
  await card.getByRole('button', { name: t('save'), exact: true }).click()
  await expect(card.getByRole('textbox')).toHaveCount(0)
  await expect(card).toContainText(line('visitors', forVisitors))
  await expect(card).toContainText(line('internal', internal))
  await expect(card).not.toContainText(t('loans.lendingNotes.empty'))
  await expectFitsOnPhone(page)

  await page.goto('/app/loans')
  await pickEntry(page, name)
  const chosen = page.locator('main form li').filter({ hasText: name })
  await expect(chosen).toContainText(line('visitors', forVisitors))
  await expect(chosen).toContainText(line('internal', internal))
  await expectFitsOnPhone(page)
})

test('the dialog to lend after a scan shows both notes', async ({ page }) => {
  test.skip(!has('modules/loans/ScanActions.tsx'), 'no loans after a scan')
  const [forVisitors, internal] = [`Only on weekends ${stamp}`, `Check the lamp first ${stamp}`]
  const uuid = await made.entry(`Stage light ${stamp}`)
  await setLendingNotes(page, uuid, { public_note: forVisitors, internal_note: internal })
  const { identifier } = await call(page, 'GET', `/api/entries/${uuid}/`)

  await page.goto('/app/codemanagement')
  await button(page, 'manageCodes.useExternalBarcodeScanner').click()
  await expect(page.getByRole('textbox', { name: t('barcodeInput.label') })).toBeFocused()
  await page.keyboard.type(identifier)
  await page.keyboard.press('Enter')
  await page.getByRole('group', { name: t('loans.title'), exact: true }).getByRole('button', { name: t('loans.scan.lend'), exact: true }).click()
  // The sheet and the window of the external scanner are dialogs too.
  const dialog = page.locator('[data-slot=dialog-content]').last()
  await expect(dialog).toContainText(line('visitors', forVisitors))
  await expect(dialog).toContainText(line('internal', internal))
  await expectFitsOnPhone(page)
})
