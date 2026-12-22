import { expect, type Browser, type Page } from '@playwright/test'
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

/** Check a page of the app at the width of a phone and go back to the width of a desktop. */
export async function expectFitsOnPhone(page: Page) {
  const size = page.viewportSize()
  await page.setViewportSize({ width: 390, height: 844 })
  await expectNoSidewaysScrolling(page)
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

/** Create a list with one required question for one entry. */
export async function createChecklist(page: Page, kind: 'lend' | 'return', entry: string, question: string) {
  const section = page.locator('main section section').filter({ hasText: t(`loans.checklists.kinds.${kind}.title`) })
  // Asking has to be switched on for each kind.
  await page.waitForLoadState('networkidle')
  const asking = section.getByRole('switch').first()
  if (!await asking.isChecked()) await asking.click()
  await expect(asking).toBeChecked()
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
