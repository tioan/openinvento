import { expect, test, type Page } from '@playwright/test'

test.use({ viewport: { width: 390, height: 844 } })

/** The layout can still change for a moment after the page has loaded, so this checks more than once. */
async function expectNoSidewaysScrolling(page: Page) {
  await expect
    .poll(() => page.locator('html').evaluate((html) => html.scrollWidth - html.clientWidth), {
      message: `${page.url()} is wider than the screen`,
      timeout: 2000,
    })
    .toBeLessThanOrEqual(0)
}

test('pages fit on a phone', async ({ page }) => {
  await page.goto('/app/areas')
  await page.getByRole('heading', { name: 'Garage', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Bicycle pump', exact: true })).toBeVisible()
  await expectNoSidewaysScrolling(page)

  await page.getByRole('heading', { name: 'Bicycle pump', exact: true }).click()
  await expect(page.locator('input[name=name]')).toHaveValue('Bicycle pump')
  await expectNoSidewaysScrolling(page)
})
