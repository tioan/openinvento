import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { addPhotos, answerQuestions, button, createArticle, expectAsked, expectFitsOnPhone, look, photoSection, takeScreenshot } from './helpers.ts'

test.skip(!has('src/components/inventory/article-photos.tsx') && !has('src/components/inventory/shared/entry-photos.tsx'), 'only one photo per article')

/** The addresses of the small versions, in their order on the page. */
const order = (page: Page) => photoSection(page).locator('li img').evaluateAll((images) => images.map((image) => (image as HTMLImageElement).src))

test('add, look at, sort and remove photos of an article', async ({ page }) => {
  await createArticle(page, `Violin ${Date.now()}`, 1)
  const section = photoSection(page)
  await addPhotos(page, ['firebrick', 'seagreen', 'royalblue'])
  const [red, green, blue] = await order(page)
  // The name of the file is stored nowhere.
  expect([red, green, blue].join()).not.toContain('IMG')
  await expect(section.locator('li img').first()).toHaveJSProperty('naturalWidth', 480)
  await expectFitsOnPhone(page)

  // Keyboard: sort without losing the button.
  const back = (number: number) => button(page, 'articles.page.photos.moveBack', { number })
  await back(1).focus()
  await page.keyboard.press('Enter')
  await expect(back(2)).toBeFocused()
  await expect(back(2)).not.toHaveAttribute('aria-disabled', 'true')
  await page.keyboard.press('Enter')
  await expect.poll(() => order(page)).toEqual([green, blue, red])
  await expect(button(page, 'articles.page.photos.moveForward', { number: 3 })).not.toHaveAttribute('aria-disabled', 'true')
  await page.reload()
  await expect.poll(() => order(page)).toEqual([green, blue, red])

  await button(page, 'articles.page.photos.open', { number: 3 }).click()
  const viewer = page.getByRole('dialog')
  const position = (number: number) => viewer.getByText(t('photoViewer.position', { number, count: 3 }), { exact: true })
  await expect(position(3)).toBeVisible()
  await expect(viewer.getByRole('img')).toHaveJSProperty('naturalWidth', 1200)
  await expect(button(page, 'photoViewer.close')).toBeFocused()
  await page.keyboard.press('ArrowRight')
  await expect(position(1)).toBeVisible()
  await page.keyboard.press('ArrowLeft')
  await page.keyboard.press('ArrowLeft')
  await expect(position(2)).toBeVisible()
  await button(page, 'photoViewer.next').click()
  await expect(position(3)).toBeVisible()
  await expectFitsOnPhone(page)
  await page.keyboard.press('Escape')
  await expect(viewer).toHaveCount(0)

  const asked = await answerQuestions(page)
  await button(page, 'articles.page.photos.remove', { number: 1 }).click()
  await look(page, 'question-photo')
  await expectAsked(page, asked)
  await expect.poll(() => order(page)).toEqual([blue, red])
  await page.reload()
  await expect.poll(() => order(page)).toEqual([blue, red])
  // The details of the article were never touched.
  await expect(page.locator('button[form=article-details-form]')).toBeEnabled()
})

test('a picture that cannot be read is named and the others are added', async ({ page }) => {
  await createArticle(page, `Cello ${Date.now()}`, 1)
  const section = photoSection(page)
  await expect(section.locator('input[type=file]')).toBeEnabled()
  await section.locator('input[type=file]').setInputFiles([{ name: 'broken.jpg', mimeType: 'image/jpeg', buffer: Buffer.from('no picture') }])
  await expect(section.getByRole('alert')).toContainText('broken.jpg')
  await addPhotos(page, ['goldenrod'])
  await expect(section.getByRole('alert')).toHaveCount(0)
  await takeScreenshot(page)
})

test('photos can be loaded again after an error', async ({ page }) => {
  await createArticle(page, `Harp ${Date.now()}`, 1)
  await addPhotos(page, ['goldenrod'])
  await page.route('**/api/entries/*/photos/', (route) => route.fulfill({ status: 500, body: '' }), { times: 1 })
  await page.reload()
  const section = photoSection(page)
  await expect(section.getByRole('alert')).toBeVisible()
  await expect(section.locator('input[type=file]')).toBeDisabled()
  await button(page, 'articles.page.photos.retry').click()
  await expect(section.getByRole('listitem')).toHaveCount(1)
  await expect(section.locator('input[type=file]')).toBeEnabled()
})
