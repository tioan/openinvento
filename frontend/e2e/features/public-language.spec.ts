import { readFileSync } from 'node:fs'
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import { frontendDirectory, has, locale, t } from '../support.ts'
import { createArticle, expectNoSidewaysScrolling, openAsVisitor, takeScreenshot } from './helpers.ts'

test.skip(!has('src/components/language-select.tsx'), 'no choice of a language on public pages')

const french = JSON.parse(readFileSync(path.join(frontendDirectory, 'src/locales/fr.json'), 'utf8'))

async function chooseFrench(page: Page) {
  await page.getByRole('combobox', { name: t('settings.languageLabel'), exact: true }).click()
  await page.getByRole('option', { name: 'Français', exact: true }).click()
  await expect(page.locator('html')).toHaveAttribute('lang', 'fr')
}

test('visitors choose a language on every public page, and the browser remembers it', async ({ browser }) => {
  for (const [address, file, texts] of [
    ['/public/sales/none', 'modules/sales/PublicSalesPage.tsx', french.sales?.public],
    ['/public/sales/requests/none', 'modules/sales/PublicSalesPage.tsx', french.visitorRequests?.page],
    ['/public/collections/none', 'modules/collections/PublicCollectionPage.tsx', french.collections?.public],
  ] as const) {
    if (!has(file)) continue
    const visitor = await openAsVisitor(browser, address)
    await expect(visitor.locator('html')).toHaveAttribute('lang', locale.slice(0, 2))
    await expect(visitor.getByRole('combobox')).toContainText(locale.startsWith('de') ? 'Deutsch' : 'English')
    await chooseFrench(visitor)
    const heading = visitor.getByRole('heading', { name: texts.notFound, exact: true })
    await expect(heading).toBeVisible()
    await expectNoSidewaysScrolling(visitor)
    await visitor.reload()
    await expect(heading).toBeVisible()
    await visitor.context().close()
  }
})

test('changing the language of the contact page keeps the message', async ({ page, browser }) => {
  await createArticle(page, `Oboe ${Date.now()}`, 1)
  const uuid = new URL(page.url()).pathname.split('/').filter(Boolean).pop()!
  const entry = await (await page.request.get(`/api/entries/${uuid}/`)).json()
  const inventories = await (await page.request.get('/api/inventories/')).json()
  const inventory = (inventories.results ?? inventories).find((item: { uuid: string }) => item.uuid === (entry.inventory?.uuid ?? entry.inventory))
  const card = page.locator('section[aria-labelledby^=publicpage-]')
  await card.getByRole('switch').click()
  await expect(card.getByRole('switch')).toBeChecked()
  await page.waitForLoadState('networkidle')

  const visitor = await openAsVisitor(browser, `/i/${inventory.identifier}/${entry.identifier}`)
  await visitor.getByRole('textbox').first().fill('Found it')
  await chooseFrench(visitor)
  await expect(visitor.getByRole('heading', { name: french.publicpage.view.title, exact: true })).toBeVisible()
  await expect(visitor.getByRole('textbox').first()).toHaveValue('Found it')
  await takeScreenshot(visitor)
})
