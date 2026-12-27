// Going from one article or area to another does not load the app again. Nothing of the page before may stay,
// or saving writes its values to the other entry.
import { expect, test, type Page } from '@playwright/test'
import { t } from './support.ts'

type Entry = { uuid: string; name: string }

async function createEntry(page: Page, values: { type: 'article' | 'area'; name: string; quantity?: number }): Promise<Entry> {
  const [inventory] = await (await page.request.get('/api/inventories/')).json()
  const token = (await page.context().cookies()).find((cookie) => cookie.name === 'csrftoken')?.value ?? ''
  const response = await page.request.post('/api/entries/', { data: { ...values, inventory: inventory.uuid }, headers: { 'X-CSRFToken': token } })
  expect(response.status()).toBe(201)
  return response.json()
}

const heading = (page: Page) => page.getByRole('main').getByRole('heading', { level: 1 })

/** Two areas that are favorites, so the sidebar leads from one to the other. */
async function twoFavoriteAreas(page: Page) {
  await page.goto('/app/dashboard')
  const first = await createEntry(page, { type: 'area', name: `Attic ${Date.now()}` })
  const second = await createEntry(page, { type: 'area', name: `Cellar ${Date.now()}` })
  await page.evaluate((areas) => {
    const favorites = areas.map(({ uuid, name }) => ({ id: `area:${uuid}`, name, url: `/app/areas/${uuid}`, icon: 'home' }))
    localStorage.setItem('openinvento:favorites', JSON.stringify(favorites))
  }, [first, second])
  return { first, second }
}

async function openFavorite(page: Page, { name }: Entry) {
  const link = page.locator('[data-slot=sidebar]').getByRole('link', { name, exact: true })
  if (!(await link.isVisible())) await page.getByText(t('sidebar.favorites'), { exact: true }).click()
  await link.click()
}

test('the form of an article holds its own values after coming from another article', async ({ page }) => {
  await page.goto('/app/dashboard')
  const first = await createEntry(page, { type: 'article', name: `Funnel ${Date.now()}`, quantity: 1 })
  const second = await createEntry(page, { type: 'article', name: `Ladle ${Date.now()}`, quantity: 7 })
  // The bell in the header leads from any page to an article, for example when its stock is low.
  await page.route('**/api/notifications/', (route) => route.fulfill({
    json: [{ uuid: second.uuid, kind: 'other', title: 'Look at the other article', message: '', link: `/app/articles/${second.uuid}`, metadata: {}, read: false, created_at: new Date().toISOString() }],
  }))

  await page.goto(`/app/articles/${first.uuid}`)
  await expect(page.locator('input[name=name]')).toHaveValue(first.name)
  await page.getByRole('button', { name: t('navActions.notifications'), exact: true }).click()
  await page.getByRole('button', { name: 'Look at the other article' }).click()

  await expect(heading(page)).toHaveText(second.name)
  await expect(page.locator('input[name=name]')).toHaveValue(second.name)
  await expect(page.locator('input[name=quantity]')).toHaveValue('7')
  await page.locator('button[form=article-details-form]').click()
  await expect(page).toHaveURL(/\/app\/areas$/)
  await page.goto(`/app/articles/${second.uuid}`)
  await expect(page.locator('input[name=name]')).toHaveValue(second.name)
  await expect(page.locator('input[name=quantity]')).toHaveValue('7')
})

test('a late answer for the area before does not replace the area of the page', async ({ page }) => {
  const { first, second } = await twoFavoriteAreas(page)
  let release = () => {}
  const held = new Promise<void>((resolve) => { release = resolve })
  await page.route((url) => url.searchParams.get('within') === first.uuid, async (route) => {
    await held
    await route.continue()
  })
  await page.goto('/app/dashboard')
  await openFavorite(page, first)
  await openFavorite(page, second)
  await expect(heading(page)).toHaveText(second.name)

  const late = page.waitForResponse((response) => response.url().includes(`within=${first.uuid}`))
  release()
  await (await late).finished()
  // Nothing on the page tells that the answer was handled, so give it a moment.
  await page.waitForTimeout(300)
  await expect(heading(page)).toHaveText(second.name)
})

test('going back closes the dialog that renames the area of the page', async ({ page }) => {
  const { first, second } = await twoFavoriteAreas(page)
  await page.goto(`/app/areas/${first.uuid}`)
  await expect(heading(page)).toHaveText(first.name)
  await openFavorite(page, second)
  await expect(heading(page)).toHaveText(second.name)
  await page.getByRole('button', { name: t('navActions.moreActions'), exact: true }).click()
  await page.getByRole('button', { name: t('navActions.rename'), exact: true }).click()
  await expect(page.locator('input[name=name]')).toHaveValue(second.name)

  await page.goBack()
  await expect(page).toHaveURL(new RegExp(`${first.uuid}$`))
  // Saving in a dialog that stayed open would give the first area the name of the second.
  await expect(page.locator('input[name=name]')).toHaveCount(0)
  await expect(heading(page)).toHaveText(first.name)
})
