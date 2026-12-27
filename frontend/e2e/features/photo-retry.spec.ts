import { expect, test, type Page } from '@playwright/test'
import { has, locale, t } from '../support.ts'
import { button, createArticle, createCollection, picture, publicLinkField, publish, salesSettings } from './helpers.ts'

test.skip(!has('src/components/card-photo.tsx'), 'a refused photo stays empty')

const pageSwitch = (page: Page) => page.getByRole('switch', { name: t('sales.public.enable') })

test.afterEach(async ({ page }) => {
  await page.goto(salesSettings)
  await expect(pageSwitch(page)).toBeVisible()
  if (await pageSwitch(page).isChecked()) await pageSwitch(page).click()
  await expect(publicLinkField(page)).toHaveCount(0)
})

/** An article with a photo, on the sales page and in a public collection. Returns the links of both pages. */
async function publishBoth(page: Page, name: string) {
  await createArticle(page, name, 1)
  const article = page.url()
  await page.locator('form input[type=file]').first().setInputFiles(await picture(page, 'main.jpg', 'seagreen'))
  await page.locator('button[form=article-details-form]').click()
  await expect(page).not.toHaveURL(article)
  await page.goto(article)
  const card = page.locator('section[aria-labelledby^=sales-]')
  await card.getByRole('switch').click()
  await card.locator('select').first().selectOption('free')
  await button(page, 'sales.save').click()
  await expect(button(page, 'sales.save')).toBeDisabled()
  await createCollection(page, `Photos ${name}`, [name])
  const collection = await publish(page)
  await page.goto(salesSettings)
  await pageSwitch(page).click()
  await page.getByRole('dialog').getByRole('button', { name: t('sales.public.confirm'), exact: true }).click()
  await expect(publicLinkField(page)).toBeVisible()
  return { sales: await publicLinkField(page).inputValue(), collection }
}

test('a refused photo is tried again for a while', async ({ page, browser }) => {
  test.setTimeout(60_000)
  const name = `Viola ${Date.now()}`
  const links = await publishBoth(page, name)

  for (const link of [links.sales, links.collection]) {
    const context = await browser.newContext({ storageState: { cookies: [], origins: [] }, locale })
    const visitor = await context.newPage()
    // The pauses between the attempts add up to more than a minute.
    await visitor.clock.install()
    let refusals = 2
    // For each address, because articles of other tests can be on the page too.
    const requested: string[] = []
    await visitor.route(/\/image\//, (route) => {
      const url = route.request().url()
      requested.push(url)
      return requested.filter((other) => other === url).length > refusals ? route.fallback() : route.fulfill({ status: 429, body: '' })
    })
    const photo = visitor.getByRole('listitem').filter({ has: visitor.getByText(name, { exact: true }) }).locator('img')
    const requests = async () => {
      const src = await photo.evaluate((image: HTMLImageElement) => image.src)
      return requested.filter((url) => url === src).length
    }
    const width = () => photo.evaluate((image: HTMLImageElement) => image.naturalWidth)
    const attempts = async (count: number) => {
      await expect(async () => {
        await visitor.clock.runFor(10_000)
        expect(await requests()).toBeGreaterThanOrEqual(count)
      }).toPass()
    }

    await visitor.goto(link)
    await expect.poll(requests).toBe(1)
    expect(await width()).toBe(0)
    await attempts(3)
    await expect.poll(width).toBeGreaterThan(0)
    // No more once it is there.
    await visitor.clock.runFor(120_000)
    expect(await requests()).toBe(3)

    // A photo that is really missing: one request and six more, then it stays empty.
    requested.length = 0
    refusals = Infinity
    await visitor.reload()
    await attempts(7)
    for (let round = 0; round < 5; round += 1) {
      await visitor.clock.runFor(120_000)
      await visitor.waitForTimeout(100)
    }
    expect(await requests()).toBe(7)
    await context.close()
  }
})
