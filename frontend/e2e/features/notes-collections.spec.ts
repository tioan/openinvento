import { expect, test } from '@playwright/test'
import { has, t } from '../support.ts'
import { call, Fixtures, selectedInventory, setLendingNotes } from './api.ts'
import { cutsNotes, expectCutNote, expectFitsOnPhone, longNote, noteField, noteLine, openAsVisitor } from './helpers.ts'

test.skip(!has('src/components/notes.tsx'), 'no notes for visitors and for members')

let made: Fixtures
test.beforeEach(async ({ page }) => {
  await page.goto('/app/collections')
  made = new Fixtures(page, (await selectedInventory(page)).uuid)
})
test.afterEach(() => made.remove())

test('a collection shows the note of an entry to visitors, its own text, or none', async ({ page, browser }) => {
  const stamp = Date.now()
  const name = `Tent ${stamp}`
  const [general, own] = [`Deposit of 20 euros ${stamp}`, `Free for members of the club ${stamp}`]
  const entry = await made.entry(name)
  await setLendingNotes(page, entry, { public_note: general })
  const collection = await made.create('collections', { name: `Camping ${stamp}`, description: '' })
  await call(page, 'POST', `/api/collections/${collection}/entries/`, { entries: [entry] })
  const published = await call(page, 'PUT', `/api/collections/${collection}/public/`, {})

  // Without a text of its own, the collection passes on what the entry says about borrowing it.
  const visitor = await openAsVisitor(browser, new URL(`/public/collections/${published.public_token}`, page.url()).href)
  const shown = visitor.getByRole('listitem').filter({ hasText: name })
  await expect(shown).toContainText(general)

  await page.goto(`/app/collections/${collection}`)
  const rows = page.getByRole('main')
  await expect(rows).toContainText(noteLine('visitors', general))
  const change = page.getByRole('button', { name: t('collections.notes.titleFor', { name }), exact: true })
  await change.click()
  const dialog = page.getByRole('dialog')
  const ownText = dialog.getByRole('switch', { name: t('collections.notes.own') })
  await expect(dialog).toContainText(general)
  await expect(ownText).not.toBeChecked()
  await expect(dialog.getByRole('textbox')).toHaveCount(0)
  // Nothing to save until something changed. Older checkouts always let the member save.
  const save = dialog.locator('button[type=submit]')
  if (cutsNotes) await expect(save).toBeDisabled()
  await ownText.click()
  await expect(save).toBeEnabled()
  await noteField(dialog, 'visitors').fill(own)
  await expectFitsOnPhone(page)
  await save.click()
  await expect(dialog).toHaveCount(0)
  await expect(rows).toContainText(noteLine('visitors', own))
  await expectFitsOnPhone(page)
  await visitor.reload()
  await expect(shown).toContainText(own)
  await expect(shown).not.toContainText(general)

  // An own text that is empty takes the note away in this collection. The entry keeps its general note.
  await change.click()
  await expect(ownText).toBeChecked()
  await noteField(dialog, 'visitors').fill('')
  await save.click()
  await expect(dialog).toHaveCount(0)
  await expect(rows.getByText(t('collections.notes.none'))).toBeVisible()
  await visitor.reload()
  await expect(shown).toBeVisible()
  await expect(shown).not.toContainText(general)
  await expect(shown).not.toContainText(own)
  await expect(shown).not.toContainText(`${t('notes.note')}:`)
  expect((await call(page, 'GET', `/api/loans/entries/${entry}/`)).notes.public_note).toBe(general)
})

test('a row of a collection cuts a long note, and its button does not open the entry', async ({ page }) => {
  test.skip(!cutsNotes, 'long notes are shown in one line')
  const stamp = Date.now()
  const text = longNote(`Deposit of 20 euros ${stamp}.`)
  const entry = await made.entry(`Canoe ${stamp}`)
  await setLendingNotes(page, entry, { public_note: text })
  const collection = await made.create('collections', { name: `Boats ${stamp}`, description: '' })
  await call(page, 'POST', `/api/collections/${collection}/entries/`, { entries: [entry] })

  const address = `/app/collections/${collection}`
  await page.goto(address)
  await expect(await expectCutNote(page.getByRole('main'))).toContainText(text)
  await expect(page.getByRole('main')).toContainText(noteLine('visitors', text))
  await expectFitsOnPhone(page)
  expect(new URL(page.url()).pathname).toBe(address)
})
