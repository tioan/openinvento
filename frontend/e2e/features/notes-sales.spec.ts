import { expect, test } from '@playwright/test'
import { has, t } from '../support.ts'
import { call, Fixtures, publishSales, selectedInventory } from './api.ts'
import { button, cutsNotes, expectCutNote, expectFitsOnPhone, longNote, noteField, noteLine, openAsVisitor } from './helpers.ts'

test.skip(!has('src/components/notes.tsx'), 'no notes for visitors and for members')

let made: Fixtures
test.beforeEach(async ({ page }) => {
  await page.goto('/app/dashboard')
  made = new Fixtures(page, (await selectedInventory(page)).uuid)
})
test.afterEach(async ({ page }) => {
  // The page belongs to the inventory, so it would stay public for the next test.
  await publishSales(page, made.inventory, false)
  await made.remove()
})

test('the internal note of an offer is for the members, the other one for visitors', async ({ page, browser }) => {
  const stamp = Date.now()
  const name = `Anvil ${stamp}`
  const [forVisitors, internal] = [`Hardly used ${stamp}`, `Not below 5 euros ${stamp}`]
  const internalLine = noteLine('internal', internal)

  await page.goto(`/app/articles/${await made.entry(name, { quantity: 3 })}`)
  const card = page.locator('section[aria-labelledby^=sales-]')
  await card.getByRole('switch').click()
  await card.locator('select').first().selectOption('free')
  await noteField(card, 'visitors').fill(forVisitors)
  await noteField(card, 'internal').fill(internal)
  await expectFitsOnPhone(page)
  await button(page, 'sales.save').click()
  await expect(button(page, 'sales.save')).toBeDisabled()
  await expect(noteField(card, 'internal')).toHaveValue(internal)

  // The members read it where they decide about the offer: in the list, and when they sell.
  await page.goto('/app/sales')
  const offer = page.locator('section[aria-labelledby=sales-offers] > ul > li').filter({ hasText: name })
  await expect(offer).toContainText(internalLine)
  await expectFitsOnPhone(page)
  await offer.getByRole('button', { name: t('sales.sellTitle', { name }), exact: true }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText(internalLine)
  await expectFitsOnPhone(page)

  // Visitors get the text for them, and nothing of the other one: not on the page and not in what the server sends.
  const link = await publishSales(page, made.inventory)
  const visitor = await openAsVisitor(browser, link)
  const article = visitor.getByRole('listitem').filter({ has: visitor.getByRole('heading', { name, exact: true }) })
  await expect(article).toContainText(forVisitors)
  await expect(visitor.getByText(internal)).toHaveCount(0)
  const sent = await (await visitor.request.get(`/api/sales/public/${link.split('/').pop()}/`)).text()
  expect(sent).toContain(forVisitors)
  expect(sent).not.toContain(internal)
})

test('the list of offers cuts a long internal note and shows the rest on request', async ({ page }) => {
  test.skip(!cutsNotes, 'long notes are shown whole')
  const stamp = Date.now()
  const [long, short] = [`Workbench ${stamp}`, `Vice ${stamp}`]
  const [longText, shortText] = [longNote(`Ask the board ${stamp}.`), `Not below 5 euros ${stamp}`]
  await call(page, 'PUT', `/api/sales/entries/${await made.entry(long)}/`, { price: null, internal_note: longText })
  await call(page, 'PUT', `/api/sales/entries/${await made.entry(short)}/`, { price: null, internal_note: shortText })

  await page.goto('/app/sales')
  const offers = page.locator('section[aria-labelledby=sales-offers] > ul > li')
  const cut = offers.filter({ hasText: long })
  // The lines that are cut hold the whole text.
  await expect(await expectCutNote(cut)).toContainText(longText)
  await expect(cut).toContainText(noteLine('internal', longText))
  await expectFitsOnPhone(page)
  // A note that fits has no button.
  const whole = offers.filter({ hasText: short })
  await expect(whole).toContainText(noteLine('internal', shortText))
  await expect(whole.getByRole('button', { name: t('notes.showMore'), exact: true })).toHaveCount(0)
})

test('visitors of the sales page hear that a text is a note, and a long one is cut', async ({ page, browser }) => {
  test.skip(!cutsNotes, 'the note is a plain paragraph')
  const stamp = Date.now()
  const [long, short] = [`Lathe ${stamp}`, `Chisel ${stamp}`]
  const [longText, shortText] = [longNote(`Only for collection ${stamp}.`), `Hardly used ${stamp}`]
  const internal = `Not below 5 euros ${stamp}`
  await call(page, 'PUT', `/api/sales/entries/${await made.entry(long)}/`, { price: null, note: longText, internal_note: internal })
  await call(page, 'PUT', `/api/sales/entries/${await made.entry(short)}/`, { price: null, note: shortText, internal_note: internal })

  const visitor = await openAsVisitor(browser, await publishSales(page, made.inventory))
  const card = (name: string) => visitor.getByRole('listitem').filter({ has: visitor.getByRole('heading', { name, exact: true }) })
  // The word in front of the text is only for screen readers.
  await expect(card(short)).toContainText(noteLine('note', shortText))
  await expect(card(short).getByText(`${t('notes.note')}:`)).toHaveClass(/sr-only/)
  await expect(card(short).getByRole('button', { name: t('notes.showMore'), exact: true })).toHaveCount(0)
  await expect(await expectCutNote(card(long))).toContainText(longText)
  await expect(card(long)).toContainText(noteLine('note', longText))
  await expectFitsOnPhone(visitor)
  await expect(visitor.getByText(internal)).toHaveCount(0)
})
