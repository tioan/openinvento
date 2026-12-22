import { expect, test, type Page } from '@playwright/test'
import { button } from './helpers.ts'

const SIZES = [{ width: 1280, height: 720 }, { width: 390, height: 844 }]

/** The first area or box from backend/scripts/seed_test_data.py. */
async function first(page: Page, type: 'area' | 'box') {
  const entries = await (await page.request.get(`/api/entries/?type=${type}`)).json()
  return (entries.results ?? entries).find((entry: { type: string }) => entry.type === type).uuid as string
}

for (const [type, path] of [['area', 'areas'], ['box', 'boxes']] as const) {
  test(`the quick actions cover nothing at the end of the page of a ${type}`, async ({ page }) => {
    await page.goto(`/app/${path}/${await first(page, type)}`)
    const actions = button(page, 'quickActions.open')
    await expect(actions).toBeVisible()
    await page.waitForLoadState('networkidle')
    for (const size of SIZES) {
      await page.setViewportSize(size)
      // Longer than the screen, whatever is in it.
      await page.locator('main section').first().evaluate((section) => { section.style.paddingTop = '100vh' })
      await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight))
      const end = await page.locator('main section').first().evaluate((section) => Math.max(
        ...[...section.children].filter((child) => !child.matches('[data-floating-create-button]')).map((child) => child.getBoundingClientRect().bottom),
      ))
      expect(end, `${size.width} px`).toBeLessThanOrEqual((await actions.boundingBox())!.y)
    }
  })
}
