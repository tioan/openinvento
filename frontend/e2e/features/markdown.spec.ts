import { expect, test, type Locator, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { expectFitsOnPhone, noteField } from './helpers.ts'
import { addMember, signInAs } from './members.ts'

test.skip(!has('src/components/ui/markdown-editor.tsx'), 'no Markdown for descriptions and notes')

// Bold text, a size whose stars are no emphasis, and a table that is wider than a phone.
const source = [
  '**Attention**: hot. Size 10*20*30 cm',
  '',
  '| part | quantity | length | diameter | material | supplier | order number |',
  '|------|---------:|-------:|---------:|----------|----------|--------------|',
  '| M3 screw | 4 | 10 mm | 3 mm | stainless steel | Hardware store | 4711-0815-M3 |',
].join('\n')

let made: Fixtures
let stamp: number
test.beforeEach(async ({ page }) => {
  await page.goto('/app/dashboard')
  made = new Fixtures(page, (await selectedInventory(page)).uuid)
  stamp = Date.now()
})
test.afterEach(() => made.remove())

/** What the page makes of `source`. The table scrolls in its place: the checks at the width of a phone rely on it. */
async function expectRendered(view: Locator) {
  await expect(view.locator('strong')).toHaveText('Attention')
  await expect(view).toContainText('Size 10*20*30 cm')
  await expect(view.locator('em')).toHaveCount(0)
  await expect(view.getByRole('cell', { name: 'M3 screw' })).toBeVisible()
  await expect(view.getByRole('columnheader')).toHaveCount(7)
}

/** The button of an editor: it is named after its field. */
const editorButton = (scope: Page | Locator, label: string, action: 'edit' | 'apply') =>
  scope.getByRole('button', { name: `${label}: ${t(`actions.${action}`)}`, exact: true })
const description = t('articles.page.fields.description')
const descriptionField = (page: Page) => page.locator('textarea[name=description]')
/** The rendered description of the form: the editor keeps the text for the form in a hidden field next to it. */
const descriptionView = (page: Page) => page.locator('#article-details-form input[type=hidden][name=description]').locator('xpath=..')
const stored = async (page: Page, article: string): Promise<string> =>
  (await call(page, 'GET', `/api/entries/${article}/`)).description.replaceAll('\r\n', '\n')

async function save(page: Page) {
  await page.locator('button[form=article-details-form]').click()
  await expect(page).not.toHaveURL(/\/articles\//)
}

test('the description of an article is shown rendered, and saving without editing keeps it', async ({ page }) => {
  const article = await made.entry(`Markdown ${stamp}`, { description: source })
  await page.goto(`/app/articles/${article}`)

  await expectRendered(descriptionView(page))
  await expect(descriptionField(page)).toHaveCount(0)
  await expectFitsOnPhone(page)

  // The field is not in the page. The form still has to send the text.
  await save(page)
  expect(await stored(page, article)).toBe(source)
})

test('the edit button opens the field, and the form saves what the preview shows', async ({ page }) => {
  const article = await made.entry(`Markdown ${stamp}`, { description: 'old text' })
  await page.goto(`/app/articles/${article}`)

  await expect(descriptionView(page)).toContainText('old text')
  await editorButton(page, description, 'edit').click()
  await expect(descriptionField(page)).toHaveValue('old text')
  await descriptionField(page).fill(source)
  await editorButton(page, description, 'apply').click()
  await expect(descriptionField(page)).toHaveCount(0)
  await expectRendered(descriptionView(page))

  await save(page)
  expect(await stored(page, article)).toBe(source)
})

test('a note about lending has a preview and is shown rendered', async ({ page }) => {
  test.skip(!has('modules/loans/EntryNotesCard.tsx'), 'no notes about lending an entry')
  await page.goto(`/app/articles/${await made.entry(`Markdown ${stamp}`)}`)

  const card = page.locator('section[aria-labelledby^=loan-notes-]')
  await card.getByRole('button', { name: t('loans.lendingNotes.edit'), exact: true }).click()
  await noteField(card, 'internal').fill(source)
  await editorButton(card, t('notes.internal'), 'apply').click()
  await expect(noteField(card, 'internal')).toHaveCount(0)
  await expectRendered(card)
  await expectFitsOnPhone(page)

  // Saved from the preview.
  await card.getByRole('button', { name: t('save'), exact: true }).click()
  await expect(editorButton(card, t('notes.internal'), 'edit')).toHaveCount(0)
  await expectRendered(card)
  await expectFitsOnPhone(page)
})

test('a Viewer reads the description of an article rendered', async ({ page, browser }) => {
  test.skip(!has('src/components/inventory/articles/article-facts.tsx'), 'no read-only view of an article')
  const article = await made.entry(`Markdown ${stamp}`, { description: source })
  const member = await addMember(page, `markdown-viewer-${stamp}`, 'viewer')
  const viewer = await signInAs(browser, `markdown-viewer-${stamp}`)

  await viewer.goto(`/app/articles/${article}`)
  await expectRendered(viewer.getByRole('main').getByRole('definition').filter({ hasText: 'Attention' }))
  await expect(viewer.getByRole('main').locator('form, textarea')).toHaveCount(0)
  await expectFitsOnPhone(viewer)

  await viewer.context().close()
  await call(page, 'DELETE', `/api/inventories/${made.inventory}/members/${member}/`)
})
