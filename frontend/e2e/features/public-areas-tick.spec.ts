import { expect, test, type Page } from '@playwright/test'
import { hasText, t } from '../support.ts'
import { button, collectionSettings, openAsVisitor, takeScreenshot } from './helpers.ts'

test.skip(!hasText('filteredList.subtreeHint'), 'Shift does not tick the areas below')

/** Call the API with the session of the page. */
async function call(page: Page, method: string, url: string, data?: object) {
  const token = (await page.context().cookies()).find((cookie) => cookie.name === 'csrftoken')?.value ?? ''
  const response = await page.request.fetch(url, { method, data, headers: { 'X-CSRFToken': token, Referer: page.url() } })
  expect(response.ok(), `${method} ${url}: ${response.status()} ${await response.text()}`).toBe(true)
  return response.status() === 204 ? null : response.json()
}

const created: string[] = []

test.afterEach(async ({ page }) => {
  await page.goto('/app/collections')
  for (const url of created.splice(0).reverse()) await call(page, 'DELETE', url)
})

test('Shift and a click on an area ticks the areas below it, not the area', async ({ page, browser }) => {
  test.setTimeout(120_000)
  const stamp = Date.now()
  await page.goto('/app/collections')
  const inventories = await call(page, 'GET', '/api/inventories/')
  const inventory = (inventories.results ?? inventories)[0].uuid as string
  const entry = async (name: string, type: string, parent?: string) => {
    const made = await call(page, 'POST', '/api/entries/', { inventory, name, type, ...(parent ? { parent } : {}) })
    created.push(`/api/entries/${made.uuid}/`)
    return made.uuid as string
  }
  const [house, cellar, pantry, kitchen] = ['House', 'Cellar', 'Pantry', 'Kitchen'].map((name) => `${name} ${stamp}`)
  const top = await entry(house, 'area')
  const below = await entry(cellar, 'area', top)
  const things = [
    await entry(`Saw ${stamp}`, 'article', await entry(pantry, 'area', below)),
    await entry(`Pot ${stamp}`, 'article', await entry(kitchen, 'area', top)),
  ]
  const collection = await call(page, 'POST', '/api/collections/', { inventory, name: `Rooms ${stamp}`, description: '' })
  const about = `/api/collections/${collection.uuid}/`
  created.push(about)
  await call(page, 'POST', `${about}entries/`, { entries: things })
  const published = await call(page, 'PUT', `${about}public/`, {})

  await page.goto(collectionSettings(`/app/collections/${collection.uuid}`))
  const list = page.getByRole('group', { name: t('filteredList.areas') })
  await expect(list).toContainText(t('filteredList.subtreeHint'))
  const box = (name: string) => list.getByRole('checkbox', { name })
  const shift = () => box(house).click({ modifiers: ['Shift'] })

  await shift()
  for (const name of [cellar, pantry, kitchen]) await expect(box(name)).toBeChecked()
  await expect(box(house)).not.toBeChecked()
  await shift()
  for (const name of [house, cellar, pantry, kitchen]) await expect(box(name)).not.toBeChecked()
  await shift()
  await takeScreenshot(page)

  const save = button(page, 'filteredList.save')
  await save.click()
  await expect(save).toBeDisabled()
  const visitor = await openAsVisitor(browser, new URL(`/public/collections/${published.public_token}`, page.url()).href)
  const answer = await (await visitor.request.get(`/api/collections/public/${published.public_token}/`)).json()
  expect(answer.areas.map((area: { name: string }) => area.name).sort()).toEqual([cellar, kitchen, pantry].sort())
})
