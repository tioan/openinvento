import { expect, test, type Page } from '@playwright/test'
import { has, hasText, t } from '../support.ts'

test.skip(!has('src/components/inventory/entry-attachments.tsx'), 'needs the attachments section')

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
  expect(await recordedUploads(page)).toEqual([['file:file.pdf', name]])

  const download = page.waitForEvent('download')
  await section(page).getByRole('link', { name: text('download', { name }) }).click()
  expect((await download).suggestedFilename()).toBe(`${name}.pdf`)

  await section(page).getByRole('button', { name: text('rename', { name }) }).click()
  await page.keyboard.press('Escape')
  await section(page).getByRole('button', { name: text('rename', { name }) }).click()
  await section(page).getByLabel(text('nameOf', { name })).fill(`${name} new`)
  await page.keyboard.press('Enter')
  await expect(section(page).getByRole('listitem').filter({ hasText: `${name} new` })).toBeVisible()
  await page.reload()
  await section(page).getByRole('button', { name: text('rename', { name: `${name} new` }) }).click()
  await section(page).getByLabel(text('nameOf', { name: `${name} new` })).fill('')
  await page.keyboard.press('Enter')
  await expect(section(page).getByRole('listitem').filter({ hasText: name })).toHaveCount(0)
  await expect(section(page).getByRole('listitem').filter({ hasText: /^PDF / }).first()).toBeVisible()
})

test('images have a number instead of the name of their file', async ({ page }) => {
  test.skip(!hasText('articles.page.attachments.imageNumber'), 'images are in the list of all attachments')
  await openArticle(page)
  await section(page).locator('input[type=file]').last().setInputFiles(png('Jane Doe at home.png'))
  await expect(section(page).getByRole('img', { name: text('imageNumber', { number: 1 }), exact: true })).toBeVisible()
  await expect(page.getByText('Jane Doe')).toHaveCount(0)
})

test('an article keeps the values of its fields', async ({ page }) => {
  await openArticle(page)
  const purchased = t('inventory.fields.purchase_date')
  const add = page.getByRole('button', { name: t('articles.page.addGlobalField', { field: purchased }) })
  if (await add.count()) await add.click()
  await page.getByLabel(purchased, { exact: true }).fill('2026-03-15')
  await page.getByRole('switch', { name: t('categoriesAndFields.dateNotifications') }).first().click()
  const on = await page.getByRole('switch', { name: t('categoriesAndFields.dateNotifications') }).first().getAttribute('aria-checked')
  await page.locator('button[form=article-details-form]').click()
  await expect(page).not.toHaveURL(/\/app\/articles\//)
  await openArticle(page)
  await expect(page.getByLabel(purchased, { exact: true })).toHaveValue('2026-03-15')
  await expect(page.getByRole('switch', { name: t('categoriesAndFields.dateNotifications') }).first()).toHaveAttribute('aria-checked', String(on))
})

test.describe('areas and boxes', () => {
  test.skip(!has('src/components/inventory/entry-fields.tsx'), 'needs details of all entry types')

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
  test.skip(!has('src/routes/inventory/ShelfPage.tsx'), 'needs the page of a shelf')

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
    await page.locator('[data-floating-create-button] > button').click()
    await page.locator('[data-floating-create-button] a[href*="/articles/new"]').click()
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
