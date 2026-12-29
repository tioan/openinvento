import { readFileSync } from 'node:fs'
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import { frontendDirectory, locale } from './support.ts'

const names: Record<string, string> = { de: 'Deutsch', en: 'English', es: 'Español', fr: 'Français' }
const first = locale.slice(0, 2)
const second = first === 'de' ? 'en' : 'de'

/** A text in a named language: this test leaves the language of the run. */
function textIn(language: string, key: string): string {
  const texts = JSON.parse(readFileSync(path.join(frontendDirectory, `src/locales/${language}.json`), 'utf8'))
  return key.split('.').reduce((part, name) => part?.[name], texts)
}

/** The entries of the upper and the lower menu: pages of the app and the help link, not areas, favorites or saved searches. */
async function entries(page: Page): Promise<string[]> {
  const links = await page.locator('[data-slot="sidebar"] a').evaluateAll((all) =>
    all.map((link) => ({ href: link.getAttribute('href') ?? '', text: (link.textContent ?? '').trim() })))
  return links.filter(({ href }) => /^\/app(\/[a-z-]+)?$/.test(href) || href.startsWith('http')).map(({ href, text }) => `${href} ${text}`)
}

/** The entries, once those of the modules and those that depend on the role are there. */
async function loadedEntries(page: Page): Promise<string[]> {
  for (const address of ['/app/loans', '/app/manage-categories-and-fields']) {
    await expect(page.locator(`[data-slot="sidebar"] a[href="${address}"]`)).toBeVisible()
  }
  return entries(page)
}

async function openLanguageSetting(page: Page, language: string) {
  await page.goto('/app/settings')
  await page.getByRole('button', { name: textIn(language, 'settings.UISettings') }).click()
  await expect(page.getByRole('combobox', { name: textIn(language, 'settings.languageLabel'), exact: true })).toBeVisible()
}

async function choose(page: Page, from: string, to: string) {
  await page.getByRole('combobox', { name: textIn(from, 'settings.languageLabel'), exact: true }).click()
  await page.getByRole('option', { name: names[to], exact: true }).click()
  // The page itself is in the new language.
  await expect(page.getByRole('combobox', { name: textIn(to, 'settings.languageLabel'), exact: true })).toBeVisible()
}

test('the sidebar follows a change of the language without a reload', async ({ page }) => {
  await openLanguageSetting(page, first)
  const inFirst = await loadedEntries(page)

  // After a reload the sidebar has always been in the chosen language: that gives the list to compare with.
  await choose(page, first, second)
  await openLanguageSetting(page, second)
  const inSecond = await loadedEntries(page)
  expect(inSecond.map((entry) => entry.split(' ')[0])).toEqual(inFirst.map((entry) => entry.split(' ')[0]))
  expect(inSecond).not.toEqual(inFirst)

  await choose(page, second, first)
  await expect.poll(() => entries(page)).toEqual(inFirst)
  await choose(page, first, second)
  await expect.poll(() => entries(page)).toEqual(inSecond)
})
