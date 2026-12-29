import { expect, test, type Page } from '@playwright/test'
import { day, has, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { expectFitsOnPhone, expectNoSidewaysScrolling, look, openAsVisitor, showLoans, takeScreenshot } from './helpers.ts'

test.skip(!has('src/components/ItemPlace.tsx'), 'requests do not say which entry they are for')

let fixtures: Fixtures

test.afterEach(async () => {
  await fixtures.remove()
})

/** Ask for entries as a visitor, with the public API. Returns the address of the private link. */
async function ask(visitor: Page, token: string, entries: string[]) {
  const response = await visitor.request.post(`/api/collections/public/${token}/requests/`, {
    data: {
      name: 'Robin Example', email: 'robin@example.org', contact: '', message: '', needs_everything: false, homepage: '',
      items: entries.map((entry) => ({ entry, quantity: 1, starts_on: day(3), ends_on: day(5) })),
    },
  })
  expect(response.ok(), `${response.status()} ${await response.text()}`).toBe(true)
  return new URL(`/public/collections/requests/${(await response.json()).token}`, visitor.url()).href
}

test('a request says which of two identical entries it is for', async ({ page, browser }) => {
  test.setTimeout(120_000)
  const stamp = Date.now()
  await page.goto('/app/collections')
  fixtures = new Fixtures(page, (await selectedInventory(page)).uuid)
  const [hall, studio] = [`Hall ${stamp}`, `Studio with a long name ${stamp}`]
  const hallId = await fixtures.entry(hall, { type: 'area' })
  const studioId = await fixtures.entry(studio, { type: 'area', parent: hallId })
  const lamp = `DMX spotlight ${stamp}`
  const lamps = [await fixtures.entry(lamp, { parent: hallId }), await fixtures.entry(lamp, { parent: studioId })]
  const identifiers: string[] = []
  for (const uuid of lamps) identifiers.push((await call(page, 'GET', `/api/entries/${uuid}/`)).identifier)

  const collection = await fixtures.create('collections', { name: `Lent ${stamp}`, description: '' })
  const about = `/api/collections/${collection}/`
  await call(page, 'POST', `${about}entries/`, { entries: lamps })
  const published = await call(page, 'PUT', `${about}public/`, {})
  await call(page, 'PATCH', `${about}public/requests/`, { requests_enabled: true })
  await call(page, 'PATCH', `${about}public/view/`, { group_identical: true })
  await call(page, 'PATCH', `${about}public/filters/`, { public_areas: [hallId, studioId] })

  const visitor = await openAsVisitor(browser, new URL(`/public/collections/${published.public_token}`, page.url()).href)
  const rows = (await (await visitor.request.get(`/api/collections/public/${published.public_token}/`)).json()).entries
  const publicIds = identifiers.map((identifier) => rows.find((row: { identifier: string }) => row.identifier === identifier).id as string)
  const both = await ask(visitor, published.public_token, publicIds)
  const one = await ask(visitor, published.public_token, [publicIds[1]])

  // The visitor's page, for several items and for one.
  await visitor.goto(both)
  const items = visitor.getByRole('list', { name: t('visitorRequests.items') }).getByRole('listitem')
  await expect(items).toHaveCount(2)
  await expect(items.nth(0)).toContainText(identifiers[0])
  await expect(items.nth(0)).toContainText(hall)
  await expect(items.nth(1)).toContainText(identifiers[1])
  await expect(items.nth(1)).toContainText(`${hall} › ${studio}`)
  await expectNoSidewaysScrolling(visitor)
  await look(visitor, 'status-several')
  await visitor.goto(one)
  await expect(visitor.getByRole('banner').or(visitor.locator('main header'))).toContainText(identifiers[1])
  await expect(visitor.locator('main header')).toContainText(`${hall} › ${studio}`)
  await expectNoSidewaysScrolling(visitor)
  await look(visitor, 'status-one')

  // The requests the visitor's browser remembers name them too.
  const tokens = [both, one].map((address) => address.split('/').at(-1))
  await visitor.evaluate((value) => window.localStorage.setItem('openinvento:remembered-loan-requests', value), JSON.stringify(tokens))
  await visitor.goto(new URL(`/public/collections/${published.public_token}`, page.url()).href)
  const remembered = visitor.locator('section').filter({ hasText: t('visitorRequests.remembered') })
  await expect(remembered).toContainText(`${lamp} (${identifiers[0]} · ${hall})`)
  await expect(remembered).toContainText(`${lamp} (${identifiers[1]} · ${hall} › ${studio})`)
  await expectNoSidewaysScrolling(visitor)
  await look(visitor, 'remembered')

  // The people who decide see both, in the list and in the dialog.
  await page.goto(`/app/collections/${collection}`)
  const requests = page.getByRole('listitem').filter({ hasText: 'robin@example.org' })
  const several = requests.filter({ hasText: t('visitorRequests.itemCount_other', { count: 2 }) })
  for (const identifier of identifiers) await expect(several.getByText(identifier, { exact: true })).toBeVisible()
  await expect(several).toContainText(`${hall} › ${studio}`)
  const single = requests.filter({ hasNotText: identifiers[0] })
  await expect(single).toContainText(identifiers[1])
  await expectFitsOnPhone(page)
  await look(page, 'request-list')
  await several.getByRole('button', { name: t('visitorRequests.accept'), exact: true }).click()
  const dialog = page.getByRole('dialog')
  for (const identifier of identifiers) await expect(dialog).toContainText(identifier)
  await expectFitsOnPhone(page)
  await takeScreenshot(page)
  await look(page, 'request-accept')
  await dialog.getByRole('button', { name: t('actions.cancel'), exact: true }).click()

  // Once accepted, the reservations of the loans page say which is which.
  const open = await call(page, 'GET', `${about}requests/`)
  const accepted = open.find((request: { items: unknown[] }) => request.items.length === 2)
  await call(page, 'POST', `${about}requests/${accepted.uuid}/accept/`, {})
  await page.goto('/app/loans')
  await showLoans(page, 'reservations')
  const reservations = page.locator('div.border-b').filter({ hasText: lamp })
  await expect(reservations).toHaveCount(2)
  await expect(reservations.filter({ hasText: identifiers[0] })).toContainText(hall)
  await expect(reservations.filter({ hasText: identifiers[1] })).toContainText(`${hall} › ${studio}`)
  await expectFitsOnPhone(page)
  await look(page, 'reservations')

  // The visitor learns nothing the public page doesn't say any more.
  await call(page, 'PATCH', `${about}public/view/`, { group_identical: false })
  await visitor.goto(both)
  await expect(items.nth(0)).toContainText(hall)
  await expect(visitor.locator('main')).not.toContainText(identifiers[0])
  await call(page, 'PATCH', `${about}public/filters/`, { public_areas: [] })
  await visitor.reload()
  await expect(items).toHaveCount(2)
  await expect(visitor.locator('main')).not.toContainText(hall)
})
