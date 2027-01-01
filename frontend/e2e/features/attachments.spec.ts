import { expect, test, type Locator, type Page } from '@playwright/test'
import { has, hasText, t } from '../support.ts'
import { answerIfAsked, answerQuestions, articleDescription, expectAsked, expectFitsOnPhone, look, takeScreenshot } from './helpers.ts'

test.skip(!has('src/components/inventory/shared/entry-attachments.tsx'), 'needs the attachments section')

const text = (key: string, values = {}) => t(`articles.page.attachments.${key}`, values)
const pdf = (name: string) => ({ name, mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4') })
const png = (name: string) => ({
  name, mimeType: 'image/png',
  buffer: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64'),
})

async function openArticle(page: Page) {
  await page.goto('/app/areas')
  await page.getByRole('heading', { name: 'Garage', exact: true }).click()
  await page.getByRole('heading', { name: 'Cordless drill', exact: true }).click()
  await expect(page.locator('input[name=quantity]')).toBeVisible()
}

/** Keep what forms send from now on. Chromium doesn't show tests the body of a request with files. */
const recordUploads = (page: Page) => page.evaluate(() => {
  const uploads: string[][] = []
  Object.assign(window, { uploads })
  const send = window.fetch
  window.fetch = (input, init) => {
    if (init?.body instanceof FormData) uploads.push(Array.from(init.body.values(), (value) => value instanceof File ? `file:${value.name}` : value))
    return send(input, init)
  }
})
const recordedUploads = (page: Page) => page.evaluate(() => (window as unknown as { uploads: string[][] }).uploads)

// Since attachments have kinds, their name and kind are changed together.
const edit = hasText('articles.page.attachments.edit') ? 'edit' : 'rename'

const section = (page: Page) => page.getByRole('region', { name: text('title') })

test('name documents at the upload, rename them and remove the name', async ({ page }) => {
  await openArticle(page)
  const file = `Invoice Jane Doe ${Date.now()}`
  await recordUploads(page)

  await section(page).locator('input[type=file]').first().setInputFiles([pdf(`${file}.pdf`), pdf('other.pdf')])
  const nameField = section(page).getByLabel(text('nameOf', { name: `${file}.pdf` }))
  await expect(nameField).toHaveValue(file)
  await section(page).getByRole('button', { name: text('dismiss', { name: 'other.pdf' }) }).click()
  const name = `Manual ${Date.now()}`
  await nameField.fill(name)
  await section(page).getByRole('button', { name: text('upload'), exact: true }).click()
  await expect(section(page).getByRole('listitem').filter({ hasText: name })).toBeVisible()
  // The name of the file doesn't leave the browser.
  expect(await recordedUploads(page)).toEqual([['file:file.pdf', name, ...(edit === 'edit' ? ['other'] : [])]])

  const download = page.waitForEvent('download')
  await section(page).getByRole('link', { name: text('download', { name }) }).click()
  expect((await download).suggestedFilename()).toBe(`${name}.pdf`)

  await section(page).getByRole('button', { name: text(edit, { name }) }).click()
  await page.keyboard.press('Escape')
  await section(page).getByRole('button', { name: text(edit, { name }) }).click()
  await section(page).getByLabel(text('nameOf', { name })).fill(`${name} new`)
  await page.keyboard.press('Enter')
  await expect(section(page).getByRole('listitem').filter({ hasText: `${name} new` })).toBeVisible()
  await page.reload()
  await section(page).getByRole('button', { name: text(edit, { name: `${name} new` }) }).click()
  await section(page).getByLabel(text('nameOf', { name: `${name} new` })).fill('')
  await page.keyboard.press('Enter')
  await expect(section(page).getByRole('listitem').filter({ hasText: name })).toHaveCount(0)
  await expect(section(page).getByRole('listitem').filter({ hasText: /^PDF / }).first()).toBeVisible()
})

test('choose the kind of documents and add links', async ({ page, context }) => {
  test.skip(!hasText('articles.page.attachments.kinds.manual'), 'needs kinds of attachments')
  await openArticle(page)
  const list = (kind: string) => section(page).getByRole('list', { name: text(`kinds.${kind}`), exact: true })
  const name = `Warranty card ${Date.now()}`
  await section(page).locator('input[type=file]').first().setInputFiles(pdf(`${name}.pdf`))
  await section(page).getByLabel(text('kindOf', { name: `${name}.pdf` })).selectOption('warranty')
  await section(page).getByRole('button', { name: text('upload'), exact: true }).click()
  await expect(list('warranty').getByRole('listitem').filter({ hasText: name })).toBeVisible()
  await section(page).getByRole('button', { name: text('edit', { name }) }).click()
  await section(page).getByLabel(text('kindOf', { name })).selectOption('receipt')
  await section(page).getByRole('button', { name: t('save'), exact: true }).click()
  await expect(list('receipt').getByRole('listitem').filter({ hasText: name })).toBeVisible()

  await section(page).getByRole('button', { name: text('addLink') }).click()
  const video = `Video ${Date.now()}`
  await section(page).getByLabel(text('linkAddress')).fill('javascript:alert(1)')
  await section(page).getByLabel(text('linkName'), { exact: true }).fill(video)
  await section(page).locator('select[name=kind]').selectOption('manual')
  await section(page).getByRole('button', { name: text('addLink') }).last().click()
  await expect(section(page).getByLabel(text('linkAddress'))).toBeVisible()
  await context.route('https://maker.example/**', (route) => route.fulfill({ body: 'maker' }))
  await section(page).getByLabel(text('linkAddress')).fill('https://maker.example/video')
  await section(page).getByRole('button', { name: text('addLink') }).last().click()
  await expect(list('manual').getByRole('listitem').filter({ hasText: video })).toContainText('maker.example')
  const opened = context.waitForEvent('page')
  await section(page).getByRole('link', { name: text('openLink', { name: video }) }).click()
  await expect(await opened).toHaveURL('https://maker.example/video')
  await answerIfAsked(page, 'articles.page.attachments.removeQuestion.title')
  await section(page).getByRole('button', { name: text('remove', { name: video }) }).click()
  await look(page, 'question-attachment')
  await expect(section(page).getByRole('listitem').filter({ hasText: video })).toHaveCount(0)
})

/** Drop files on an element, or paste them there. */
const give = (target: Locator, event: 'drop' | 'paste', files: { name: string; mimeType: string; buffer: Buffer }[], text = '') =>
  target.evaluate((element, { event, files, text }) => {
    const transfer = new DataTransfer()
    for (const { name, type, data } of files) transfer.items.add(new File([Uint8Array.from(atob(data), (byte) => byte.charCodeAt(0))], name, { type }))
    if (text) transfer.setData('text/plain', text)
    const options = { bubbles: true, cancelable: true }
    if (event === 'paste') return element.dispatchEvent(new ClipboardEvent('paste', { ...options, clipboardData: transfer }))
    element.dispatchEvent(new DragEvent('dragover', { ...options, dataTransfer: transfer }))
    return element.dispatchEvent(new DragEvent('drop', { ...options, dataTransfer: transfer }))
  }, { event, text, files: files.map(({ name, mimeType, buffer }) => ({ name, type: mimeType, data: buffer.toString('base64') })) })

test('drop and paste files', async ({ page }) => {
  test.skip(!has('src/hooks/use-incoming-files.ts'), 'needs drag and drop')
  await openArticle(page)
  await expect(section(page).getByText(text('dropHint'))).toBeVisible()
  await give(section(page), 'drop', [pdf('Dropped.pdf'), { name: 'tool.exe', mimeType: 'application/octet-stream', buffer: Buffer.from('MZ') }])
  await expect(section(page).getByRole('alert')).toContainText('tool.exe')
  await expect(section(page).getByLabel(text('nameOf', { name: 'Dropped.pdf' }))).toHaveValue('Dropped')
  await give(page.locator('body'), 'paste', [pdf('Pasted.pdf')])
  await expect(section(page).getByLabel(text('nameOf', { name: 'Pasted.pdf' }))).toHaveValue('Pasted')

  // Text for a text field stays there, even if a file comes with it.
  await give(await articleDescription(page), 'paste', [pdf('With text.pdf')], 'some text')
  await expect(section(page).getByLabel(text('nameOf', { name: 'With text.pdf' }))).toHaveCount(0)
  // Next to the section, a file is refused instead of replacing the page.
  expect(await give(page.locator('h1').first(), 'drop', [pdf('Missed.pdf')])).toBe(false)
  await expect(section(page).getByLabel(text('nameOf', { name: 'Missed.pdf' }))).toHaveCount(0)
})

test('images have a number instead of the name of their file', async ({ page }) => {
  test.skip(!hasText('articles.page.attachments.imageNumber'), 'images are in the list of all attachments')
  await openArticle(page)
  await section(page).locator('input[type=file]').last().setInputFiles(png('Jane Doe at home.png'))
  await expect(section(page).getByRole('img', { name: text('imageNumber', { number: 1 }), exact: true })).toBeVisible()
  await expect(page.getByText('Jane Doe')).toHaveCount(0)
})

test('images are in the list of all attachments, with a preview', async ({ page }) => {
  test.skip(!hasText('articles.page.attachments.noName'), 'needs one list for all attachments')
  await openArticle(page)
  await section(page).locator('input[type=file]').first().setInputFiles(png('Jane Doe at home.png'))
  // The name of an image is not suggested, because it says little and can be personal.
  await expect(section(page).getByLabel(text('nameOf', { name: 'Jane Doe at home.png' }))).toHaveValue('')
  await section(page).getByLabel(text('kindOf', { name: 'Jane Doe at home.png' })).selectOption('receipt')
  await section(page).getByRole('button', { name: text('upload'), exact: true }).click()
  await expect(page.getByLabel(/Jane Doe/)).toHaveCount(0)
  const image = section(page).getByRole('list', { name: text('kinds.receipt'), exact: true }).getByRole('listitem').filter({ hasText: /^PNG / }).first()
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await section(page).evaluate((element) => element.scrollWidth - element.clientWidth)).toBeLessThanOrEqual(0)
  await takeScreenshot(page)
  await image.getByRole('button', { name: new RegExp(`^${t('photoViewer.open', { name: 'PNG .+' })}$`) }).click()
  await expect(page.getByRole('dialog').getByRole('img')).toBeVisible()
  await page.getByRole('button', { name: t('photoViewer.close') }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
})

test('an article keeps the values of its fields', async ({ page }) => {
  await openArticle(page)
  const purchased = t('inventory.fields.purchase_date')
  // The field of the category. Not the global one as well: fields with the same key share an input on main.
  await page.getByLabel(purchased, { exact: true }).fill('2026-03-15')
  const notify = page.getByRole('switch', { name: t('categoriesAndFields.dateNotifications') }).first()
  const on = await notify.getAttribute('aria-checked') !== 'true'
  await notify.click()
  await expect(notify).toHaveAttribute('aria-checked', String(on))
  await page.locator('button[form=article-details-form]').click()
  await expect(page).not.toHaveURL(/\/app\/articles\//)
  await openArticle(page)
  await expect(page.getByLabel(purchased, { exact: true })).toHaveValue('2026-03-15')
  await expect(notify).toHaveAttribute('aria-checked', String(on))
})

test.describe('areas and boxes', () => {
  test.skip(!has('src/components/inventory/shared/entry-fields.tsx'), 'needs details of all entry types')

  for (const type of ['area', 'box']) {
    test(`a ${type} has fields and attachments`, async ({ page }) => {
      await page.goto('/app/areas')
      await page.getByRole('heading', { name: 'Kitchen', exact: true }).click()
      if (type === 'box') await page.getByRole('heading', { name: 'Pantry box', exact: true }).click()
      await expect(page).toHaveURL(type === 'box' ? /\/app\/boxes\/[0-9a-f-]+$/ : /\/app\/areas\/[0-9a-f-]+$/)

      const fields = page.getByRole('region', { name: t('entryFields.title') })
      const purchased = t('inventory.fields.purchase_date')
      // The stock is only counted for articles.
      await expect(fields.getByRole('button', { name: t('articles.page.addGlobalField', { field: purchased }) })).toBeVisible()
      await expect(fields.getByText(t('inventory.fields.minimum_quantity'))).toHaveCount(0)
      await fields.getByRole('button', { name: t('articles.page.addGlobalField', { field: purchased }) }).click()
      await fields.getByLabel(purchased, { exact: true }).fill('2026-03-14')
      await fields.getByRole('button', { name: t('save'), exact: true }).click()
      await expect(fields.getByRole('button', { name: t('save'), exact: true })).toHaveCount(0)

      const name = `Plan ${Date.now()}`
      await section(page).locator('input[type=file]').first().setInputFiles(pdf(`${name}.pdf`))
      await section(page).getByRole('button', { name: text('upload'), exact: true }).click()
      await expect(section(page).getByRole('listitem').filter({ hasText: name })).toBeVisible()

      await page.reload()
      await expect(fields.getByLabel(purchased, { exact: true })).toHaveValue('2026-03-14')
      await expect(section(page).getByRole('listitem').filter({ hasText: name })).toBeVisible()
      await fields.getByRole('button', { name: t('articles.page.removeGlobalField', { field: purchased }) }).click()
      await fields.getByRole('button', { name: t('save'), exact: true }).click()
      await expect(fields.getByRole('button', { name: t('save'), exact: true })).toHaveCount(0)
      await page.reload()
      await expect(fields.getByRole('button', { name: t('articles.page.addGlobalField', { field: purchased }) })).toBeVisible()
    })
  }
})

test.describe('shelves', () => {
  test.skip(!has('src/routes/inventory/shelf-page.tsx'), 'needs the page of a shelf')

  test('a shelf has a page with its content, fields and attachments', async ({ page }) => {
    await page.goto('/app/areas')
    await page.getByRole('heading', { name: 'Garage', exact: true }).click()
    await page.getByRole('button', { name: t('areas.detail.actions.shelf'), exact: true }).click()
    const name = `Shelf ${Date.now()}`
    await page.locator('input[name=name]').fill(name)
    await page.getByRole('dialog').locator('button[type=submit]').click()
    await page.getByRole('button', { name: t('shelves.open', { name }), exact: true }).click()
    await expect(page).toHaveURL(/\/app\/shelves\/[0-9a-f-]+$/)
    const shelf = new URL(page.url()).pathname

    // A new article starts on this shelf.
    await page.locator('[data-floating-create-button]:visible > button').click()
    await page.locator('[data-floating-create-button]:visible a[href*="/articles/new"]').click()
    await page.locator('input[name=name]').fill(`Content of ${name}`)
    await page.locator('button[form=article-create-form]').click()
    await expect(page).not.toHaveURL(/articles\/new/)
    await page.goto(shelf)
    await expect(page.getByRole('heading', { name: `Content of ${name}`, exact: true })).toBeVisible()

    await section(page).locator('input[type=file]').first().setInputFiles(pdf('Assembly.pdf'))
    await section(page).getByRole('button', { name: text('upload'), exact: true }).click()
    await expect(section(page).getByRole('listitem').filter({ hasText: 'Assembly' })).toBeVisible()
    await expect(page.getByRole('region', { name: t('entryFields.title') })).toBeVisible()

    await page.getByRole('button', { name: t('shelves.edit') }).click()
    await page.locator('input[name=name]').fill(`${name} B`)
    await page.getByRole('dialog').locator('select[name=area]').selectOption({ label: 'Kitchen' })
    await page.getByRole('dialog').locator('button[type=submit]').click()
    await expect(page.getByRole('heading', { name: `${name} B`, exact: true })).toBeVisible()
    await page.getByRole('link', { name: t('boxes.backToArea') }).click()
    await expect(page.getByRole('heading', { name: 'Kitchen', exact: true })).toBeVisible()
    await expect(page.getByText(`${name} B`, { exact: true })).toBeVisible()
  })
})

test.describe('photos of all entry types', () => {
  test.skip(!has('src/components/inventory/shared/entry-photos.tsx'), 'needs photos of all entry types')

  const photoText = (key: string, values = {}) => t(`articles.page.photos.${key}`, values)
  const photos = (page: Page) => page.getByRole('region', { name: photoText('titleAll'), exact: true })
  const mainPhoto = (page: Page) => photos(page).getByRole('button', { name: photoText('openMain') }).locator('img')
  const answer = (page: Page, accept: boolean) => answerQuestions(page, { accept })

  test('the first photo of a place is the main one, and another one can replace it', async ({ page }) => {
    await page.goto('/app/areas')
    await page.getByRole('button', { name: t('areas.newArea') }).first().click()
    const name = `Attic ${Date.now()}`
    await page.locator('input[name=name]').fill(name)
    await page.getByRole('dialog').locator('button[type=submit]').click()
    await page.getByRole('heading', { name, exact: true }).click()

    await expect(photos(page).locator('input[type=file]')).toBeEnabled()
    await photos(page).locator('input[type=file]').setInputFiles([png('a.png'), png('b.png')])
    await expect(mainPhoto(page)).toBeVisible()
    await expect(photos(page).getByRole('listitem')).toHaveCount(2)
    const source = async () => new URL((await mainPhoto(page).getAttribute('src'))!, page.url()).pathname
    const first = await source()

    // It isn't public, so the page asks first.
    const refused = await answer(page, false)
    await photos(page).getByRole('button', { name: photoText('makeMain', { number: 2 }) }).click()
    await look(page, 'question-main-photo')
    await expectAsked(page, refused)
    expect(await source()).toBe(first)
    const accepted = await answer(page, true)
    await photos(page).getByRole('button', { name: photoText('makeMain', { number: 2 }) }).click()
    await expectAsked(page, accepted)
    await expect.poll(source).not.toBe(first)
    await expect(photos(page).getByRole('listitem')).toHaveCount(2)
    const second = await source()
    await expectFitsOnPhone(page)
    await takeScreenshot(page)

    await page.goto('/app/areas')
    const card = page.getByRole('article').filter({ has: page.getByRole('heading', { name, exact: true }) })
    await expect(card.locator('img')).toHaveAttribute('src', new RegExp(`${second}(\\?small=1)?$`))
    await card.click()
    await answer(page, true)
    await photos(page).getByRole('button', { name: photoText('removeMain') }).click()
    await look(page, 'question-main-photo-remove')
    await expect(photos(page).getByRole('listitem')).toHaveCount(1)
    await page.reload()
    await expect(photos(page).getByRole('listitem')).toHaveCount(1)
    await expect(mainPhoto(page)).toHaveCount(0)
  })

  test('pasted pictures go to the photos, or to the attachments if they are pasted there', async ({ page }) => {
    await page.goto('/app/areas')
    await page.getByRole('heading', { name: 'Kitchen', exact: true }).click()
    await page.getByRole('heading', { name: 'Pantry box', exact: true }).click()
    // The page of the area has photos too, and is there until the box has loaded.
    await expect(page.getByRole('heading', { name: 'Pantry box', exact: true, level: 1 })).toBeVisible()
    // The photos are there once more can be added.
    await expect(photos(page).locator('input[type=file]')).toBeEnabled()
    const before = await photos(page).getByRole('listitem').count()
    await give(page.locator('body'), 'paste', [png('screen.png')])
    await expect(photos(page).getByRole('listitem')).toHaveCount(before + 1)
    await expect(section(page).getByLabel(text('nameOf', { name: 'screen.png' }))).toHaveCount(0)
    await give(section(page).getByRole('button', { name: text('addLink') }), 'paste', [png('receipt.png')])
    await expect(section(page).getByLabel(text('nameOf', { name: 'receipt.png' }))).toBeVisible()
    await expect(photos(page).getByRole('listitem')).toHaveCount(before + 1)
    await give(photos(page), 'drop', [png('dropped.png')])
    await expect(photos(page).getByRole('listitem')).toHaveCount(before + 2)
  })

  test('a further photo of an article becomes its image, and an unsaved change to the image is dropped', async ({ page }) => {
    await openArticle(page)
    const further = page.getByRole('region', { name: photoText('title'), exact: true })
    await expect(further.locator('input[type=file]')).toBeEnabled()
    const before = await further.getByRole('listitem').count()
    await further.locator('input[type=file]').setInputFiles(png('a.png'))
    await expect(further.getByRole('listitem')).toHaveCount(before + 1)
    await page.getByRole('main').locator('form input[type=file]').first().setInputFiles(png('unsaved.png'))
    const image = page.getByRole('main').locator('form').getByRole('img').first()
    await expect(image).toHaveAttribute('src', /^blob:/)
    await answer(page, true)
    await further.getByRole('button', { name: photoText('makeMain', { number: before + 1 }) }).click()
    await expect(image).toHaveAttribute('src', /\/photos\//)
    const path = new URL((await image.getAttribute('src'))!, page.url()).pathname
    await page.reload()
    await expect(image).toHaveAttribute('src', new RegExp(`${path}$`))
  })
})
