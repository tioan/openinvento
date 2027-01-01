import { readFileSync } from 'node:fs'
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import { frontendDirectory, has } from '../support.ts'
import { button, createArticle, createCollection, picture } from './helpers.ts'

const card = 'src/components/inventory/shared/entity-cards.tsx'
test.skip(!has(card) || !readFileSync(path.join(frontendDirectory, card), 'utf8').includes('CardPhoto'), 'cards load all photos at once')

test('lists for members load small photos when they are needed and try a refused one again', async ({ page }) => {
  test.setTimeout(60_000)
  const name = `Cello ${Date.now()}`
  await createArticle(page, name, 1)
  const article = page.url()
  await page.locator('form input[type=file]').first().setInputFiles(await picture(page, 'cello.jpg', 'sienna'))
  await page.locator('button[form=article-details-form]').click()
  await expect(page).not.toHaveURL(article)
  const area = page.url()
  await page.goto(article)
  const offer = page.locator('section[aria-labelledby^=sales-]')
  await offer.getByRole('switch').click()
  await offer.locator('select').first().selectOption('free')
  await button(page, 'sales.save').click()
  await expect(button(page, 'sales.save')).toBeDisabled()
  await createCollection(page, `Photos ${name}`, [name])
  const collection = page.url()

  const requested: string[] = []
  await page.route(/\/media\//, (route) => {
    const url = route.request().url()
    requested.push(url)
    return requested.filter((other) => other === url).length > 1 ? route.fallback() : route.fulfill({ status: 429, body: '' })
  })
  // Each page shows the article in an element of its own.
  const search = async (page: Page) => {
    await page.goto('/app/search')
    await page.locator('main form input').fill(name)
    await page.locator('main form button[type=submit]').click()
  }
  const pages: [string, (page: Page) => Promise<unknown>, string][] = [
    ['area', (page) => page.goto(area), 'article'],
    ['search', search, 'article'],
    ['collection', (page) => page.goto(collection), 'main a'],
    ['sales', (page) => page.goto('/app/sales'), 'main li'],
  ]
  for (const [place, open, element] of pages) {
    await test.step(place, async () => {
      requested.length = 0
      await open(page)
      const photo = page.locator(element).filter({ hasText: name }).locator('img').first()
      await expect(photo).toHaveAttribute('loading', 'lazy')
      await expect(photo).toHaveAttribute('src', /\/media\/articles\/[^?]+\?small=1$/)
      // Refused once, then there, in the small size.
      await expect.poll(() => photo.evaluate((image: HTMLImageElement) => image.naturalWidth), { timeout: 10_000 }).toBe(480)
      const src = await photo.evaluate((image: HTMLImageElement) => image.src)
      expect(requested.filter((url) => url === src)).toHaveLength(2)
    })
  }
})
