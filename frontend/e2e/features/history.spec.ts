import { expect, test, type Page } from '@playwright/test'
import { has, hasText, t } from '../support.ts'
import { Fixtures, call, selectedInventory } from './api.ts'
import { addPhotos, answerIfAsked, answerQuestions, button, createArticle, expectFitsOnBoth, expectNoSidewaysScrolling, look, photoSection } from './helpers.ts'

test.skip(!has('src/components/inventory/shared/entry-history.tsx'), 'no history')

const trigger = (page: Page) => page.locator('[data-slot=collapsible-trigger]').filter({ has: page.getByText(t('history.title'), { exact: true }) })
const card = (page: Page) => page.locator('[data-slot=collapsible]').filter({ has: trigger(page) })
const rows = (page: Page) => card(page).getByRole('listitem')
const changed = (field: string, before: string, after: string) => t('history.changed', { field: t(`history.fields.${field}`), before, after })
const settings = (page: Page, changes: object) => call(page, 'PATCH', '/api/instance-settings/', changes)

let things: Fixtures

test.beforeEach(async ({ page }) => {
  await page.goto('/app/dashboard')
  things = new Fixtures(page, (await selectedInventory(page)).uuid)
})

test('the card of an article', async ({ page }) => {
  await createArticle(page, 'Pocket lamp', 12)
  const path = new URL(page.url()).pathname
  await expect(trigger(page)).toContainText(t('history.createdBy', { name: '', date: '' }).split(',')[0].trim())
  // The changes are behind a click.
  await expect(rows(page)).toHaveCount(0)
  await page.locator('input[name=name]').fill('Head lamp')
  await page.locator('input[name=quantity]').fill('9')
  await page.locator('button[form=article-details-form]').click()
  await expect(page).toHaveURL(/\/app\/areas\/[0-9a-f-]+$/)

  await page.goto(path)
  await trigger(page).click()
  await expect(rows(page)).toHaveCount(3)
  await expect(card(page)).toContainText(changed('quantity', '12', '9'))
  await expect(card(page)).toContainText(changed('name', 'Pocket lamp', 'Head lamp'))
  await expect(rows(page).last()).toContainText(t('history.kinds.entry_created'))
  await trigger(page).scrollIntoViewIfNeeded()
  await look(page, 'history-article')
  await expectFitsOnBoth(page)
})

test('boxes, areas and shelves have a card, and older changes come in steps', async ({ page }) => {
  const area = await things.entry('History hall', { type: 'area' })
  const other = await things.entry('History attic', { type: 'area' })
  const shelf = await things.entry('History shelf', { type: 'shelf', parent: area })
  const box = await things.entry('History box', { type: 'box', parent: area })
  await call(page, 'PATCH', `/api/entries/${box}/`, { parent: other })
  for (let step = 1; step <= 20; step += 1) await call(page, 'PATCH', `/api/entries/${box}/`, { description: `Step ${step}` })

  await page.goto(`/app/boxes/${box}`)
  await trigger(page).click()
  await expect(rows(page)).toHaveCount(20)
  await button(page, 'history.more').click()
  await expect(rows(page)).toHaveCount(22)
  await expect(button(page, 'history.more')).toHaveCount(0)
  await expect(card(page)).toContainText(t('history.moved', { before: 'History hall', after: 'History attic' }))
  await expectNoSidewaysScrolling(page)

  await page.goto(`/app/areas/${area}`)
  await trigger(page).click()
  await expect(rows(page)).toHaveText([new RegExp(t('history.kinds.entry_created'))])
  await page.goto(`/app/shelves/${shelf}`)
  await trigger(page).click()
  await expect(rows(page)).toHaveText([new RegExp(t('history.kinds.entry_created'))])
  await things.remove()
})

test('attachments and further photos show up at once, without a name after they are deleted', async ({ page }) => {
  test.skip(!hasText('history.attachmentAdded'), 'only the main photo is recorded')
  await createArticle(page, `History drill ${Date.now()}`, 1)
  await trigger(page).click()
  await expect(rows(page)).toHaveCount(1)
  const newest = rows(page).first()

  const files = page.locator('[data-entry-attachments]')
  const text = (key: string, values = {}) => t(`articles.page.attachments.${key}`, values)
  const about = (name: string, kind: string) => `${name} (${text(`kinds.${kind}`)}, PDF)`
  await files.locator('input[type=file]').first().setInputFiles({ name: 'Invoice Jane Doe.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4') })
  await files.getByRole('button', { name: text('upload'), exact: true }).click()
  await expect(newest).toContainText(t('history.attachmentAdded', { attachment: about('Invoice Jane Doe', 'other') }))

  await files.getByRole('button', { name: text('edit', { name: 'Invoice Jane Doe' }) }).click()
  await files.getByLabel(text('nameOf', { name: 'Invoice Jane Doe' })).fill('Bill')
  await files.getByLabel(text('kindOf', { name: 'Invoice Jane Doe' })).selectOption('receipt')
  await page.keyboard.press('Tab')
  await files.getByRole('button', { name: t('save'), exact: true }).click()
  await expect(newest).toContainText(t('history.attachmentRenamed', { attachment: about('Bill', 'receipt') }))
  await expect(newest).toContainText(t('history.attachmentKindOf', { name: 'Bill', before: text('kinds.other'), after: text('kinds.receipt') }))
  await expect(card(page)).not.toContainText('Jane Doe')
  await answerIfAsked(page, 'articles.page.attachments.removeQuestion.title')
  await files.getByRole('button', { name: text('remove', { name: 'Bill' }) }).click()
  await expect(newest).toContainText(t('history.attachmentRemoved', { attachment: `${text('kinds.receipt')}, PDF` }))
  await expect(card(page)).not.toContainText('Bill')
  await expect(rows(page)).toHaveCount(4)

  await addPhotos(page, ['firebrick', 'seagreen'])
  await expect(rows(page)).toHaveCount(6)
  await expect(newest).toContainText(t('history.furtherPhotosAdded_one'))
  const entry = new URL(page.url()).pathname.split('/').at(-1)
  await call(page, 'PATCH', `/api/entries/${entry}/photos/`, { is_public: true })
  await button(page, 'articles.page.photos.moveBack', { number: 1 }).click()
  // Sorting is not recorded, but the card loads again.
  await expect(rows(page)).toHaveCount(7)
  await expect(newest).toContainText(t('history.furtherPhotosShown_other', { count: 2 }))
  await answerQuestions(page)
  await button(page, 'articles.page.photos.remove', { number: 1 }).click()
  await expect(photoSection(page).locator('li')).toHaveCount(1)
  await expect(newest).toContainText(t('history.furtherPhotosRemoved_one'))
  await trigger(page).scrollIntoViewIfNeeded()
  await look(page, 'history-files')
  await expectFitsOnBoth(page)
})

test('an administrator chooses to keep the names of attachments', async ({ page }) => {
  test.skip(!hasText('settings.admin.history.keepAttachmentNames'), 'only the main photo is recorded')
  const lamp = await things.entry('History lamp')
  const attach = () => call(page, 'POST', `/api/article-attachments/?entry=${lamp}`, { link: 'https://example.org/', name: 'Shop of Jane Doe' })
  const removed = (attachment: string) => t('history.attachmentRemoved', { attachment })
  const openCard = async () => {
    await page.goto(`/app/articles/${lamp}`)
    await trigger(page).click()
    await expect(rows(page)).not.toHaveCount(0)
  }
  const openSettings = async () => {
    await page.goto('/app/settings')
    await page.getByRole('button', { name: new RegExp(t('settings.admin.generalSettings')) }).click()
  }
  const names = page.getByRole('switch', { name: t('settings.admin.history.keepAttachmentNames') })
  const about = `${t('articles.page.attachments.kinds.other')}, ${t('history.link')}`
  try {
    await openSettings()
    await expect(names).not.toBeChecked()
    await names.click()
    await expect(names).toBeChecked()
    await expect.poll(async () => (await call(page, 'GET', '/api/instance-settings/')).history_keeps_attachment_names).toBe(true)
    await names.scrollIntoViewIfNeeded()
    await look(page, 'history-settings-attachments')
    await expectFitsOnBoth(page)
    await call(page, 'DELETE', `/api/article-attachments/?id=${(await attach()).id}`)
    await openCard()
    await expect(rows(page).first()).toContainText(removed(`Shop of Jane Doe (${about})`))

    // Refused at first, because switching it off deletes the names.
    await openSettings()
    await answerQuestions(page, { accept: false })
    await names.click()
    await expect(names).toBeChecked()
    await answerQuestions(page)
    await names.click()
    await expect(names).not.toBeChecked()
    await openCard()
    await expect(rows(page).first()).toContainText(removed(about))
    await expect(card(page)).not.toContainText('Jane Doe')
  } finally {
    await settings(page, { history_keeps_attachment_names: false })
    await things.remove()
  }
})

test('the list of the inventory has deleted entries and filters', async ({ page }) => {
  const kept = await things.entry('Kept hammer', { quantity: 2 })
  const gone = await call(page, 'POST', '/api/entries/', { inventory: things.inventory, name: 'Lost hammer', type: 'article' })
  await call(page, 'PATCH', `/api/entries/${kept}/`, { quantity: 1 })
  await call(page, 'DELETE', `/api/entries/${gone.uuid}/`)

  await page.goto('/app/inventory-settings')
  await page.getByRole('button', { name: new RegExp(t('history.menuDescription')) }).click()
  await expect(page).toHaveURL(/inventory-settings\/history$/)
  // The breadcrumb is a list too; only changes have a time.
  const list = page.getByRole('main').getByRole('listitem').filter({ has: page.locator('time') })
  await expect(list.first()).toContainText('Lost hammer')
  await expect(list.first()).toContainText(t('history.kinds.entry_deleted'))
  await expect(page.getByRole('main').getByRole('link', { name: 'Lost hammer' })).toHaveCount(0)
  await look(page, 'history-inventory')
  await expectFitsOnBoth(page)

  await page.getByRole('combobox', { name: t('history.filterKind'), exact: true }).selectOption('entry_quantity_changed')
  await expect(list.first()).toContainText('Kept hammer')
  await expect(list.first()).toContainText(changed('quantity', '2', '1'))
  await expect(page.getByRole('main').getByText(t('history.kinds.entry_deleted'), { exact: true }).and(page.locator('p'))).toHaveCount(0)
  await page.getByRole('combobox', { name: t('history.filterPerson'), exact: true }).selectOption({ index: 1 })
  await expect(list.first()).toContainText('Kept hammer')
  await page.getByRole('main').getByRole('link', { name: 'Kept hammer' }).first().click()
  await expect(page).toHaveURL(new RegExp(`/app/articles/${kept}$`))
  await things.remove()
})

test('the export asks whether to name people', async ({ page }) => {
  await page.goto('/app/inventory-settings/data')
  const names = page.getByRole('checkbox', { name: t('history.exportNames') })
  await expect(names).toBeChecked()
  for (const wanted of [true, false]) {
    await names.setChecked(wanted)
    const [request] = await Promise.all([
      page.waitForRequest(/\/export\//),
      button(page, 'settings.inventory.exportCsv').click(),
    ])
    expect(new URL(request.url()).searchParams.get('history_names')).toBe(String(wanted))
    await expect(button(page, 'settings.inventory.exportCsv')).toBeEnabled()
  }
  await expectFitsOnBoth(page)
})

test('an administrator chooses how long the history is kept', async ({ page }) => {
  await page.goto('/app/settings')
  await page.getByRole('button', { name: new RegExp(t('settings.admin.generalSettings')) }).click()
  const keep = page.getByLabel(t('settings.admin.history.keepLabel'), { exact: true })
  await expect(keep).toHaveValue('forever')
  try {
    // Refused at first: nothing changes, because the shorter time deletes something.
    await answerQuestions(page, { accept: false })
    await keep.selectOption('1_year')
    await expect(keep).toHaveValue('forever')
    await answerQuestions(page)
    await keep.selectOption('1_year')
    await expect(keep).toHaveValue('1_year')
    await expect.poll(async () => (await call(page, 'GET', '/api/instance-settings/')).entry_history).toBe('1_year')
    const names = page.getByRole('switch', { name: t('settings.admin.history.keepNames') })
    await names.click()
    await expect(names).toBeChecked()
    await expect.poll(async () => (await call(page, 'GET', '/api/instance-settings/')).history_keeps_names).toBe(true)
    await keep.scrollIntoViewIfNeeded()
    await look(page, 'history-settings')
    await expectFitsOnBoth(page)

    await settings(page, { entry_history: 'off' })
    const silent = await things.entry('Silent bell')
    await page.goto(`/app/articles/${silent}`)
    await expect(page.locator('input[name=name]')).toHaveValue('Silent bell')
    await expect(trigger(page)).toHaveCount(0)
  } finally {
    await settings(page, { entry_history: 'forever', history_keeps_names: false })
    await things.remove()
  }
})
