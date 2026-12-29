import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { button, collectionSettings, expectNoSidewaysScrolling, openAsVisitor, takeScreenshot } from './helpers.ts'

test.skip(!has('modules/collections/PublicGroupCard.tsx'), 'identical entries are not shown together')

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

test('identical entries appear once, with a list of each one', async ({ page, browser }) => {
  test.setTimeout(120_000)
  const stamp = Date.now()
  await page.goto('/app/collections')
  const inventories = await call(page, 'GET', '/api/inventories/')
  const inventory = (inventories.results ?? inventories)[0].uuid as string
  const entry = async (data: object) => {
    const made = await call(page, 'POST', '/api/entries/', { inventory, ...data })
    created.push(`/api/entries/${made.uuid}/`)
    return made as { uuid: string; identifier: string }
  }
  const [hall, loft] = [`Hall ${stamp}`, `Loft ${stamp}`]
  const rooms = [await entry({ name: hall, type: 'area' }), await entry({ name: loft, type: 'area' })]
  const lamp = `Spotlight ${stamp}`
  const lamps = [
    await entry({ name: lamp, type: 'article', parent: rooms[0].uuid }),
    await entry({ name: lamp.toLowerCase(), type: 'article', parent: rooms[1].uuid }),
    await entry({ name: lamp, type: 'article', parent: rooms[0].uuid, quantity: 2 }),
  ]
  const boxes = await entry({ name: `Crates ${stamp}`, type: 'article', parent: rooms[1].uuid, quantity: 5 })
  const collection = await call(page, 'POST', '/api/collections/', { inventory, name: `Lent ${stamp}`, description: '' })
  const about = `/api/collections/${collection.uuid}/`
  created.push(about)
  await call(page, 'POST', `${about}entries/`, { entries: [...lamps.map(({ uuid }) => uuid), boxes.uuid] })
  const published = await call(page, 'PUT', `${about}public/`, {})
  await call(page, 'PATCH', `${about}public/filters/`, { public_areas: rooms.map(({ uuid }) => uuid) })
  await call(page, 'PATCH', `${about}public/requests/`, { requests_enabled: true })
  const link = new URL(`/public/collections/${published.public_token}`, page.url()).href

  // Nothing is grouped, and no identifier is public, until the owner says so.
  const visitor = await openAsVisitor(browser, link)
  const cards = visitor.locator('main ul > li').filter({ has: visitor.locator('p') })
  await expect(visitor.getByText(lamp, { exact: true })).toHaveCount(2)
  await expect(visitor.locator('main')).not.toContainText(lamps[0].identifier)

  await page.goto(collectionSettings(`/app/collections/${collection.uuid}`))
  const toggle = page.getByRole('switch', { name: t('collections.public.identical') })
  await toggle.click()
  await expect(toggle).toHaveAttribute('aria-checked', 'true')
  await takeScreenshot(page)

  await visitor.reload()
  const group = cards.filter({ hasText: `${lamp} · ${t('collections.public.pieces_other', { count: 4 })}` }).first()
  await expect(group).toBeVisible()
  for (const { identifier } of lamps) await expect(group.getByText(identifier, { exact: true })).toBeVisible()
  await expect(group.getByText(hall)).toHaveCount(2)
  await expect(group.getByText(loft)).toHaveCount(1)
  // One entry of several pieces says how many it is; it has no twin, so no identifier.
  await expect(visitor.getByText(`Crates ${stamp} · ${t('collections.public.pieces_other', { count: 5 })}`)).toBeVisible()
  await expect(visitor.locator('main')).not.toContainText(boxes.identifier)
  await expectNoSidewaysScrolling(visitor)
  await takeScreenshot(visitor)

  // Asking to borrow stays for one of them, and the form says which.
  await group.getByRole('button', { name: t('collections.requests.askFor', { name: `${lamp.toLowerCase()} (${lamps[1].identifier})` }) }).click()
  await expect(visitor.getByRole('dialog')).toContainText(lamps[1].identifier)
  await visitor.getByRole('dialog').getByRole('button', { name: t('collections.cancel'), exact: true }).click()

  // The search finds an identifier, and the group lists only what fits.
  await visitor.goto(`${link}?q=${lamps[1].identifier}`)
  await expect(visitor.getByText(lamps[1].identifier, { exact: true })).toBeVisible()
  await expect(visitor.getByText(lamps[0].identifier, { exact: true })).toHaveCount(0)
  await visitor.goto(`${link}?room=${encodeURIComponent(loft)}`)
  await expect(visitor.getByText(lamps[1].identifier, { exact: true })).toBeVisible()
  await expect(visitor.getByText(lamps[0].identifier, { exact: true })).toHaveCount(0)

  // The compact list of phones, then the table.
  await visitor.goto(`${link}?view=table`)
  await expect(visitor.getByText(`${lamp} · ${t('collections.public.pieces_other', { count: 4 })}`)).toBeVisible()
  for (const { identifier } of lamps) await expect(visitor.getByText(identifier, { exact: true })).toBeVisible()
  await expectNoSidewaysScrolling(visitor)
  await takeScreenshot(visitor)

  await visitor.setViewportSize({ width: 1280, height: 800 })
  const body = visitor.locator('tbody').filter({ hasText: `${lamp} · ${t('collections.public.pieces_other', { count: 4 })}` })
  await expect(body.getByRole('row')).toHaveCount(4)
  // Room by room: the two in the Hall come before the one in the Loft.
  await expect(body.getByRole('rowheader').nth(3)).toContainText(lamps[1].identifier)
  await takeScreenshot(visitor)
  await visitor.goto(link)
  await expect(visitor.getByText(lamps[0].identifier, { exact: true })).toBeVisible()
  await expectNoSidewaysScrolling(visitor)
  await takeScreenshot(visitor)

  // Switched off again, the identifiers are gone.
  await page.goto(collectionSettings(`/app/collections/${collection.uuid}`))
  await toggle.click()
  await expect(toggle).toHaveAttribute('aria-checked', 'false')
  await visitor.reload()
  await expect(visitor.getByText(lamp, { exact: true })).toHaveCount(2)
  await expect(visitor.locator('main')).not.toContainText(lamps[0].identifier)
})
