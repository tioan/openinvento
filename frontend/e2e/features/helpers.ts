import { expect, test, type Browser, type Page } from '@playwright/test'
import { locale, t } from '../support.ts'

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

/** A visitor with a phone and without a session. */
export async function openAsVisitor(browser: Browser, url: string) {
  const context = await browser.newContext({ storageState: { cookies: [], origins: [] }, viewport: { width: 390, height: 844 }, locale })
  const page = await context.newPage()
  await page.goto(url)
  return page
}

export const button = (page: Page, key: string, values?: Record<string, string | number>) =>
  page.getByRole('button', { name: t(key, values), exact: true })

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

/** Switch the public view on and return its address. */
export async function publish(page: Page): Promise<string> {
  await page.locator('[id^=collection-public-]').first().click()
  await page.getByRole('dialog').getByRole('button', { name: t('collections.public.confirm'), exact: true }).click()
  const link = page.getByRole('textbox', { name: t('collections.public.link') })
  await expect(link).toBeVisible()
  return link.inputValue()
}

/** Open a new article with this quantity. */
export async function createArticle(page: Page, name: string, quantity: number) {
  await page.goto('/app/areas')
  await page.getByRole('heading', { name: 'Garage', exact: true }).click()
  await page.locator('[data-floating-create-button] > button').click()
  await page.locator('[data-floating-create-button] a[href$="/articles/new"]').click()
  await page.locator('input[name=name]').fill(name)
  await page.locator('input[name=quantity]').fill(String(quantity))
  await page.locator('button[form=article-create-form]').click()
  await page.getByRole('heading', { name, exact: true }).click()
  await expect(page.locator('input[name=quantity]')).toHaveValue(String(quantity))
}
