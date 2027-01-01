import { expect, test, type Browser, type Locator, type Page } from '@playwright/test'
import { has, hasText, locale, t } from '../support.ts'

/** The page may not be wider than the screen. Waits a moment, because the layout changes after a resize. */
export async function expectNoSidewaysScrolling(page: Page) {
  await expect.soft
    .poll(() => page.locator('html').evaluate((html) => html.scrollWidth - html.clientWidth), {
      message: `${page.url()} is wider than the screen`,
      timeout: 2000,
    })
    .toBeLessThanOrEqual(0)
}

let screenshots = 0

/** E2E_SCREENSHOTS names a folder for pictures of the pages at the width of a phone, to look at them. */
export async function takeScreenshot(page: Page) {
  const folder = process.env.E2E_SCREENSHOTS
  if (!folder) return
  screenshots += 1
  const name = new URL(page.url()).pathname.replace(/[^a-z]+/gi, '-').slice(0, 40)
  await page.screenshot({ path: `${folder}/${test.info().title.replace(/\W+/g, '-').slice(0, 40)}-${screenshots}${name}.png`, fullPage: true })
}

/** Check a page of the app at the width of a phone and go back to the width of a desktop. */
export async function expectFitsOnPhone(page: Page) {
  const size = page.viewportSize()
  await page.setViewportSize({ width: 390, height: 844 })
  await expectNoSidewaysScrolling(page)
  await takeScreenshot(page)
  if (size) await page.setViewportSize(size)
}

/** Take a picture at the width of a desktop, then check the page at the width of a phone. */
export async function expectFitsOnBoth(page: Page) {
  await expectNoSidewaysScrolling(page)
  await takeScreenshot(page)
  await expectFitsOnPhone(page)
}

/** A visitor with a phone and without a session. */
export async function openAsVisitor(browser: Browser, url: string) {
  const context = await browser.newContext({ storageState: { cookies: [], origins: [] }, viewport: { width: 390, height: 844 }, locale })
  const page = await context.newPage()
  await page.goto(url)
  return page
}

export const button = (page: Page, key: string, values?: Record<string, string | number>) =>
  page.getByRole('button', { name: t(key, values), exact: true })

/** The icons for an entry on its page. Without an action that the role allows there is no bar. */
export const entryActions = (page: Page) => page.getByRole('group', { name: t('entryActions.title'), exact: true })

/** An action in that bar: another part of the page can have a button of the same name, like "Delete". */
export const entryAction = (page: Page, key: string) => entryActions(page).getByRole('button', { name: t(key), exact: true })

/** Open the list of all actions, which the bar has on a phone. Only there is "Delete", and what doesn't fit in the row. */
export async function openEntryActions(page: Page) {
  await entryAction(page, 'entryActions.all').click()
  const list = page.getByRole('dialog', { name: t('entryActions.title'), exact: true })
  await expect(list).toBeVisible()
  return list
}

/** An action in the open menu of a card. The bar of the page can have an icon of the same name, which has no text. */
export const menuAction = (page: Page, key: string) => page.getByRole('main').getByRole('button', { name: t(key), exact: true }).filter({ hasText: t(key) })

/** Pick an article or box in the search field for entries. */
export async function pickEntry(page: Page, name: string) {
  const field = page.getByRole('combobox').first()
  // The field ignores what is typed while the page switches it on, so open the list first.
  await expect(async () => {
    await field.click()
    await expect(page.locator('[data-slot=combobox-content]').getByRole('option').first()).toBeVisible({ timeout: 1000 })
  }).toPass()
  await field.fill(name)
  await page.getByRole('option', { name, exact: true }).click()
  await expect(page.locator('[data-slot=combobox-content]')).toHaveCount(0)
}

export async function createCollection(page: Page, name: string, entries: string[]) {
  await page.goto('/app/collections')
  await page.locator('main form input').fill(name)
  await page.locator('main form button[type=submit]').click()
  await expect(page.getByRole('heading', { name, level: 1 })).toBeVisible()
  for (const entry of entries) {
    await pickEntry(page, entry)
    await button(page, 'collections.addEntry').click()
    await expect(page.getByRole('main').getByRole('link', { name: entry })).toBeVisible()
    await expect(page.getByRole('combobox').first()).toHaveValue('')
  }
}

/** The field with the public link. Its text moved once other modules used it too. */
export const publicLinkField = (page: Page) =>
  page.getByRole('textbox', { name: t(hasText('publicLink.link') ? 'publicLink.link' : 'collections.public.link') })

/** The public page and the currency of sales. Older checkouts have them on the sales page itself. */
export const salesSettings = has('modules/sales/SalesSettingsPage.tsx') ? '/app/inventory-settings/sales' : '/app/sales'

/** Show another list of the sales page that is open. Older checkouts show all of them at once. */
export async function showSales(page: Page, list: 'offers' | 'kits' | 'sold') {
  if (!hasText('sales.lists.label')) return
  await page.getByRole('group', { name: t('sales.lists.label') }).getByRole('button', { name: t(`sales.lists.${list}`), exact: true }).click()
}

export type LoanList = 'loans' | 'own-requests' | 'requests' | 'problems' | 'reservations'

/** The button of a list of the loans page. It is named by its value, because its text ends with a number. */
export const loanList = (page: Page, list: LoanList) =>
  page.getByRole('group', { name: t('loans.lists.label'), exact: true }).locator(`[data-value="${list}"]`)

/** Show another list of the loans page that is open. Older checkouts show all of them at once. */
export async function showLoans(page: Page, list: LoanList) {
  if (hasText('loans.lists.label')) await loanList(page, list).click()
}

export type CollectionList = 'entries' | 'kits' | 'collections'

/** The button of a list on the page of a collection. It is named by its value, because its text ends with a number. */
export const collectionList = (page: Page, list: CollectionList) =>
  page.getByRole('group', { name: t('collections.lists.label'), exact: true }).locator(`[data-value="${list}"]`)

/** Show another list of the collection whose page is open. Older checkouts show all of them at once. */
export async function showCollection(page: Page, list: CollectionList) {
  if (hasText('collections.lists.label')) await collectionList(page, list).click()
}

/** The key of a text about requests of visitors. They moved once other modules used them too. */
export const visitorText = (key: string) => hasText(`visitorRequests.${key}`) ? `visitorRequests.${key}` : `collections.requests.${key}`

/** Whether one of these files is there. A part of the pages moved once other pages used it too. */
export const hasOne = (...paths: string[]) => paths.some(has)

/** The key of a text about filters, search results and photos of a list. They moved once other pages used them too. */
export function listText(key: string) {
  if (hasText('filteredList.label')) return `filteredList.${key}`
  if (key.startsWith('openPhotos')) return `sales.public.${key}`
  return key.startsWith('found') || key === 'showMore' ? `sales.${key}` : `sales.filters.${key}`
}

/** Whether a collection has its settings on a page of their own. Older checkouts have them at the end of its page. */
const collectionSettingsPage = has('modules/collections/CollectionSettingsPage.tsx')

/** The address of the settings of a collection, from the address of its page. */
export const collectionSettings = (address: string) => collectionSettingsPage ? `${address}/settings` : address

/** From the page of a collection to its settings: the public view, requests, filters and the owner. */
export async function openCollectionSettings(page: Page) {
  if (!collectionSettingsPage) return
  await page.getByRole('main').getByRole('link', { name: t('collections.toSettings'), exact: true }).click()
  await expect(page.getByRole('heading', { name: t('collections.settings.title'), level: 1 })).toBeVisible()
}

/** And back to the page of the collection. */
export async function leaveCollectionSettings(page: Page) {
  if (!collectionSettingsPage) return
  await page.getByRole('main').getByRole('link', { name: t('collections.settings.back'), exact: true }).click()
  await expect(page.getByRole('main').getByRole('link', { name: t('collections.toSettings'), exact: true })).toBeVisible()
}

/** Whether deleting a collection has a block of its own at the end of its settings. Older checkouts have the button under the owner. */
export const collectionDangerZone = hasText('collections.danger.title')

/** That block. Only with collectionDangerZone: older checkouts have no text for its heading. The page itself is a section too. */
export const collectionDanger = (page: Page) =>
  page.getByRole('main').locator('section').filter({ has: page.getByRole('heading', { name: t('collections.danger.title'), exact: true }) }).last()

/** "Delete collection" in the settings of a collection that are open. */
export const deleteCollectionButton = (page: Page) =>
  (collectionDangerZone ? collectionDanger(page) : page.getByRole('main')).getByRole('button', { name: t('collections.delete'), exact: true })

/** Switch the public view of the collection whose page is open on and return its address. */
export async function publish(page: Page): Promise<string> {
  await openCollectionSettings(page)
  await page.locator('[id^=collection-public-]').first().click()
  await page.getByRole('dialog').getByRole('button', { name: t('collections.public.confirm'), exact: true }).click()
  const link = publicLinkField(page)
  await expect(link).toBeVisible()
  const address = await link.inputValue()
  await leaveCollectionSettings(page)
  return address
}

/** Let visitors ask for entries of the public collection whose page is open. */
export async function allowRequests(page: Page) {
  await openCollectionSettings(page)
  await page.getByRole('switch', { name: t('collections.requests.enable') }).click()
  await expect(page.getByRole('switch', { name: t(visitorText('membersDecide')) })).toBeVisible()
  await leaveCollectionSettings(page)
}

/** The input of a default field on the page of an article, by its key. Its name has the ID of the field. */
export const fieldInput = (page: Page, key: string) =>
  page.locator('#article-details-form').getByLabel(t(`inventory.fields.${key}`), { exact: true })

/** Open a new article with this quantity. */
export async function createArticle(page: Page, name: string, quantity: number) {
  await page.goto('/app/areas')
  await page.getByRole('heading', { name: 'Garage', exact: true }).click()
  await page.locator('[data-floating-create-button]:visible > button').click()
  await page.locator('[data-floating-create-button]:visible a[href$="/articles/new"]').click()
  await page.locator('input[name=name]').fill(name)
  await page.locator('input[name=quantity]').fill(String(quantity))
  await page.locator('button[form=article-create-form]').click()
  await page.getByRole('heading', { name, exact: true }).click()
  await expect(page.locator('input[name=quantity]')).toHaveValue(String(quantity))
}

/** Two new articles, 2 of the first in each kit. Returns their names. */
export async function createKit(page: Page, name: string) {
  const [clamp, saw] = [`Clamp ${name}`, `Saw ${name}`]
  await createArticle(page, clamp, 6)
  await createArticle(page, saw, 2)
  await page.goto('/app/loans/kits')
  await button(page, 'loans.kits.new').click()
  await page.locator('main form input').first().fill(name)
  await pickEntry(page, clamp)
  await pickEntry(page, saw)
  await page.locator('main form input[type=number]').first().fill('2')
  await page.locator('main form button[type=submit]').click()
  await expect(page.getByRole('heading', { name, exact: true })).toBeVisible()
  return { clamp, saw }
}

/**
 * Whether descriptions and notes are Markdown. Their field is an editor then: it may show the rendered text, or a
 * button when it is empty, and it has the field only after its button "Edit" was used.
 */
export const hasMarkdown = has('src/components/ui/markdown-editor.tsx')

/** The button of a Markdown editor. It is named after the field of the editor. */
export const editorButton = (scope: Page | Locator, label: string, action: 'edit' | 'apply') =>
  scope.getByRole('button', { name: `${label}: ${t(`actions.${action}`)}`, exact: true })

/**
 * A field for a description or a note, ready for typing: an editor that shows the rendered text or is empty is
 * opened first. `field` finds the field once it is there, `label` is the label of the editor.
 */
export async function openEditor(scope: Page | Locator, field: Locator, label: string): Promise<Locator> {
  if (!hasMarkdown) return field
  const edit = editorButton(scope, label, 'edit')
  await expect(field.or(edit)).toBeVisible()
  if (await edit.isVisible()) await edit.click()
  return field
}

/** The description of the article page. With Markdown it is shown rendered until it is edited. */
export const articleDescription = (page: Page) =>
  openEditor(page, page.locator('textarea[name=description]'), t('articles.page.fields.description'))

/**
 * The field for a note, by who reads it: visitors of public pages, or the members only. Every page names it the same,
 * by its label alone: the hint below it is its description.
 */
export const noteField = (scope: Page | Locator, kind: 'visitors' | 'internal') =>
  scope.getByRole('textbox', { name: t(`notes.${kind}`), exact: true })

/**
 * What says who reads a note. A plain field has the hint as its description; the Markdown editor stands in a group
 * that has it, so that it also describes the rendered text.
 */
export const noteHint = (scope: Page | Locator, kind: 'visitors' | 'internal') =>
  // The field inside the group is looked for from the group, so its locator starts at the page.
  hasMarkdown ? scope.getByRole('group').filter({ has: noteField('page' in scope ? scope.page() : scope, kind) }) : noteField(scope, kind)

/**
 * A note with its label, as the text of what shows it. Rendered notes have the label on a line of its own, older
 * checkouts in front of the text.
 */
const escaped = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
export const noteLine = (kind: 'visitors' | 'internal' | 'note', text: string) =>
  new RegExp(`${escaped(t(`notes.${kind}`))}:\\s*${escaped(text)}`)

/** Whether lists and cards cut long notes to three lines. Older checkouts show the whole text everywhere. */
export const cutsNotes = hasText('notes.showMore')

/** A note as long as the server allows, which no list or card shows in three lines. */
export const longNote = (start: string) => `${start} ${'Please read this to the end. '.repeat(40)}`.slice(0, 999) + '.'

/** A note in a list or card is cut, and its button shows the rest and cuts it again. Returns its paragraph. */
export async function expectCutNote(scope: Page | Locator) {
  const more = scope.getByRole('button', { name: t('notes.showMore'), exact: true })
  await expect(more).toHaveAttribute('aria-expanded', 'false')
  const lines = scope.locator(`[id="${await more.getAttribute('aria-controls')}"]`)
  const hidden = () => lines.evaluate((element) => element.scrollHeight - element.clientHeight)
  await expect.poll(hidden).toBeGreaterThan(1)
  await more.click()
  const less = scope.getByRole('button', { name: t('notes.showLess'), exact: true })
  await expect(less).toHaveAttribute('aria-expanded', 'true')
  await expect(more).toHaveCount(0)
  await expect.poll(hidden).toBeLessThanOrEqual(1)
  await less.click()
  await expect(more).toHaveAttribute('aria-expanded', 'false')
  await expect.poll(hidden).toBeGreaterThan(1)
  return lines
}

/** The text of an offer for visitors. It was the last field until offers got an internal note below it. */
export const offerNote = (scope: Page | Locator) =>
  hasText('notes.visitors') ? noteField(scope, 'visitors') : scope.getByRole('textbox').last()

/** Put a kit up for sale for 40 euros. Returns its entry on the sales page. */
export async function offerKit(page: Page, name: string) {
  await page.goto('/app/sales?view=kits')
  await page.getByLabel(t('sales.kits.choose')).selectOption({ label: name })
  await button(page, 'sales.kits.offer').click()
  const dialog = page.getByRole('dialog')
  await dialog.locator('select').first().selectOption('price')
  await dialog.locator('input[type=number]').fill('40')
  // Only asked as long as the inventory has no currency.
  if (await dialog.locator('select').count() > 1) await dialog.locator('select').last().selectOption('EUR')
  await offerNote(dialog).fill('Everything you need')
  await expectFitsOnPhone(page)
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  return page.locator('section[aria-labelledby=sales-kits] > ul > li').filter({ hasText: name })
}

/** A picture in one color for a file field. */
export async function picture(page: Page, name: string, color: string, width = 1200, height = 900) {
  const base64 = await page.evaluate(([fill, w, h]) => {
    const canvas = Object.assign(document.createElement('canvas'), { width: w, height: h })
    const context = canvas.getContext('2d')!
    context.fillStyle = fill
    context.fillRect(0, 0, w, h)
    return canvas.toDataURL('image/jpeg').split(',')[1]
  }, [color, width, height] as const)
  return { name, mimeType: 'image/jpeg', buffer: Buffer.from(base64, 'base64') }
}

/** The section with the further photos of an article, on its page. */
export const photoSection = (page: Page) => page.locator('section').filter({ has: page.getByRole('heading', { name: t('articles.page.photos.title'), exact: true }) }).last()

/** Add further photos to the open article, one for each color. */
export async function addPhotos(page: Page, colors: string[]) {
  const files = []
  for (const color of colors) files.push(await picture(page, `IMG_${color}.jpg`, color))
  const items = photoSection(page).getByRole('listitem')
  const before = await items.count()
  const input = photoSection(page).locator('input[type=file]')
  // setInputFiles() also fills a disabled field, and the page ignores that until the list has loaded.
  await expect(input).toBeEnabled()
  await input.setInputFiles(files)
  await expect(items).toHaveCount(before + colors.length)
}

/** With E2E_SHOTS=<folder>, keep pictures of the page at the width of a desktop and of a phone, to look at them. */
export async function look(page: Page, name: string) {
  const folder = process.env.E2E_SHOTS
  if (!folder) return
  const size = page.viewportSize()
  for (const [suffix, viewport] of [['desktop', { width: 1280, height: 900 }], ['phone', { width: 390, height: 844 }]] as const) {
    await page.setViewportSize(viewport)
    await page.waitForTimeout(250)
    await page.screenshot({ path: `${folder}/${name}-${suffix}.png` })
  }
  if (size) await page.setViewportSize(size)
}

const loanSettingsPage = has('modules/loans/LoanSettingsPage.tsx')

/** Where the loan rules of the inventory are set: their page in the inventory settings, or the loans page before it. */
export const loanSettings = loanSettingsPage ? '/app/inventory-settings/loans' : '/app/loans'

/** Create a list with one required question for one entry. The page of the checklists is open, before and after. */
export async function createChecklist(page: Page, kind: 'lend' | 'return', entry: string, question: string) {
  const section = page.locator('main section section').filter({ hasText: t(`loans.checklists.kinds.${kind}.title`) })
  // Asking has to be switched on for each kind.
  if (loanSettingsPage) {
    await page.goto(loanSettings)
    // The row is named by its title and its hint.
    const asking = page.getByRole('main').getByRole('switch', { name: t(`loans.checklists.kinds.${kind}.title`) })
    if (!await asking.isChecked()) await asking.click()
    await expect(asking).toBeChecked()
    await page.getByRole('main').getByRole('link', { name: t('loans.settings.toChecklists'), exact: true }).click()
    await expect(section.getByText(t('loans.checklists.switchedOn'))).toBeVisible()
  } else {
    await page.waitForLoadState('networkidle')
    const asking = section.getByRole('switch').first()
    if (!await asking.isChecked()) await asking.click()
    await expect(asking).toBeChecked()
  }
  await section.getByRole('button', { name: t('loans.checklists.new'), exact: true }).click()
  await section.getByRole('button', { name: t('loans.checklists.place.entry'), exact: true }).click()
  await pickEntry(page, entry)
  await section.getByRole('button', { name: t('loans.checklists.addItem'), exact: true }).click()
  await section.locator('li').getByRole('textbox').fill(question)
  await section.getByRole('switch', { name: t('loans.checklists.required') }).check()
  await expectFitsOnPhone(page)
  await section.locator('form button[type=submit]').click()
  await expect(section.locator('form')).toHaveCount(0)
  await expect(section.getByText(question)).toBeVisible()
}

export const selectionBar = (page: Page) => page.getByRole('toolbar', { name: t('inventory.selection.label') })

/** The action for selected entries: a button of the bar, or an item of its menu or, on a phone, of its sheet. */
export async function openSelectionAction(page: Page, name: string) {
  const bar = selectionBar(page)
  // The bar can still switch between both after a resize.
  const menus = ['inventory.selection.more', 'inventory.selection.actions'].filter(hasText).map((key) => t(key))
  const entry = menus.reduce(
    (found, menu) => found.or(bar.getByRole('button', { name: menu, exact: true })),
    bar.getByRole('button', { name, exact: true }),
  )
  const direct = bar.getByRole('button', { name, exact: true })
  const inMenu = page.getByRole('menuitem', { name }).or(page.getByRole('dialog').getByRole('button', { name })).first()
  await expect(async () => {
    if (await direct.isVisible() || await inMenu.isVisible()) return
    await entry.last().click({ timeout: 1000 })
    await expect(inMenu).toBeVisible({ timeout: 1000 })
  }).toPass({ timeout: 10_000 })
  return await direct.isVisible() ? direct : inMenu
}

export const runSelectionAction = async (page: Page, name: string) => (await openSelectionAction(page, name)).click()

type Answer = { accept: boolean; left: number; asked: string[] }
const answers = new WeakMap<Page, Answer[]>()

/** The answer to the next question on this page. Nobody waits for one: it is cancelled, as the browser does with its own. */
function nextAnswer(page: Page, text: string) {
  const answer = answers.get(page)?.find(({ left }) => left > 0)
  if (!answer) return false
  answer.left -= 1
  answer.asked.push(text)
  return answer.accept
}

/**
 * Answers what a page asks before it deletes or replaces something. Call it before the click that asks:
 * it answers the next question, `times` of them, or every one from here on with `times: 'all'`, and goes ahead unless
 * `accept` is false. Returns the list that the texts of these questions are added to.
 *
 * The app asks in its own confirm dialog, which is answered before the next step or check of the test that waits for
 * the page. Older checkouts, and pages that have not moved to that dialog, ask with the browser's.
 */
export async function answerQuestions(page: Page, { accept = true, times = 1 }: { accept?: boolean; times?: number | 'all' } = {}) {
  const asked: string[] = []
  let waiting = answers.get(page)
  if (!waiting) {
    waiting = []
    answers.set(page, waiting)
    page.on('dialog', (dialog) => {
      // Leaving a page with unsaved changes is no question of the app. Without a listener it is accepted, too.
      if (dialog.type() === 'beforeunload') void dialog.accept()
      else void (nextAnswer(page, dialog.message()) ? dialog.accept() : dialog.dismiss())
    })
    // The footer has "Cancel" first and the action last.
    const question = page.locator('[data-slot=dialog-content][role=alertdialog]')
    await page.addLocatorHandler(question, async () => {
      const text = await question.locator('[data-slot=dialog-header]').innerText()
      const buttons = question.locator('[data-slot=dialog-footer]').getByRole('button')
      await (nextAnswer(page, text) ? buttons.last() : buttons.first()).click()
    })
  }
  waiting.push({ accept, left: times === 'all' ? Infinity : times, asked })
  return asked
}

/** The same for a question that only newer checkouts ask: nothing waits for it where the app has no text `key`. */
export const answerIfAsked = async (page: Page, key: string, options?: Parameters<typeof answerQuestions>[1]) =>
  hasText(key) ? answerQuestions(page, options) : []

/**
 * Waits until the questions of a list of `answerQuestions` were asked and answered, `count` of them. The dialog of
 * the app is only answered while a step or a check looks at the page. Reading a value, `expect.poll` and
 * `page.reload()` do not, and neither does a question that comes after an answer of the server.
 */
export async function expectAsked(page: Page, asked: string[], count = 1) {
  await expect(async () => {
    await expect(page.locator('body')).toBeVisible()
    expect(asked).toHaveLength(count)
  }).toPass({ timeout: 15_000 })
}
