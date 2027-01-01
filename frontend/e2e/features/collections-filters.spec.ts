import { expect, test, type Page } from '@playwright/test'
import { hasText, t } from '../support.ts'
import { addPhotos, button, createCollection, createKit, expectFitsOnPhone, expectNoSidewaysScrolling, listText, openAsVisitor, look, openCollectionSettings, picture, publish, takeScreenshot } from './helpers.ts'

test.skip(!hasText('collections.filters.hint'), 'public collections have no filters')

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

/** Create something in the inventory. It is deleted after the test. */
async function create(page: Page, kind: string, data: object) {
  const inventories = await call(page, 'GET', '/api/inventories/')
  const made = await call(page, 'POST', `/api/${kind}/`, { inventory: (inventories.results ?? inventories)[0].uuid, ...data })
  created.push(`/api/${kind}/${made.uuid}/`)
  return made.uuid as string
}

const collectionUuid = (page: Page) => new URL(page.url()).pathname.split('/').filter(Boolean).pop()!

test('visitors filter and search a public collection', async ({ page, browser }) => {
  test.setTimeout(90_000)
  const stamp = Date.now()
  const kit = `Bench ${stamp}`
  const { clamp, saw } = await createKit(page, kit)
  const [lamps, tools] = [`Lamps ${stamp}`, `Tools ${stamp}`]
  const types: Record<string, string> = {}
  for (const name of [lamps, tools]) types[name] = await create(page, 'article-categories', { name })
  const tagNames = [`Tag a ${stamp}`, `Tag b internal ${stamp}`]
  const tags: string[] = []
  for (const name of tagNames) tags.push(await create(page, 'tags', { name, color: '#6b7280' }))
  const inventories = await call(page, 'GET', '/api/inventories/')
  const inventory = (inventories.results ?? inventories)[0].uuid
  const fields = await call(page, 'GET', `/api/category-fields/?inventory=${inventory}`)
  const field = (fields.results ?? fields).find((other: { key: string; category: string | null }) => other.key === 'manufacturer' && !other.category).uuid
  const describe = (type: string, manufacturer: string, chosen: string[]) => ({
    category: types[type], tags: chosen, field_values_input: [{ field, value: manufacturer }],
  })
  const name = (what: string) => `Aa ${what} ${stamp}`
  await page.goto('/app/collections')
  await createCollection(page, `Shed ${stamp}`, [])
  const url = `/api/collections/${collectionUuid(page)}/`
  created.push(url)
  const entries = await call(page, 'GET', `/api/entries/?inventory=${inventory}&type=article`)
  const uuidOf = (article: string) => (entries.results ?? entries).find((entry: { name: string }) => entry.name === article).uuid
  await call(page, 'PATCH', `/api/entries/${uuidOf(clamp)}/`, describe(tools, 'Bessey', []))
  await call(page, 'PATCH', `/api/entries/${uuidOf(saw)}/`, describe(tools, 'Disston', []))
  const added = [uuidOf(clamp)]
  for (const [what, type, manufacturer, chosen] of [['bulb', lamps, 'Hue', tags], ['strip', lamps, 'HUE', []], ['shade', lamps, 'Ikea', [tags[0]]]] as const) {
    const entry = await create(page, 'entries', { name: name(what), type: 'article', quantity: 1 })
    await call(page, 'PATCH', `/api/entries/${entry}/`, describe(type, manufacturer, [...chosen]))
    added.push(entry)
  }
  // Enough for a second step.
  for (let number = 1; number <= 24; number++) added.push(await create(page, 'entries', { name: `Zz ${String(number).padStart(2, '0')} ${stamp}`, type: 'article', quantity: 1 }))
  await call(page, 'POST', `${url}entries/`, { entries: added })
  const kits = await call(page, 'GET', `${url}kits/candidates/`)
  const kitId = kits.find((other: { name: string }) => other.name === kit).id
  await call(page, 'POST', `${url}kits/`, { kits: [kitId] })
  // The tests of the loans expect to be alone with their kits.
  created.push(`/api/entries/${uuidOf(clamp)}/`, `/api/entries/${uuidOf(saw)}/`, `/api/loans/kits/${kitId}/`)
  await page.reload()
  const link = await publish(page)
  await openCollectionSettings(page)
  const requests = page.getByRole('switch', { name: t('collections.requests.enable') })
  await requests.click()
  await expect(requests).toBeChecked()

  // Nothing is released yet. The rest of the list comes while scrolling.
  const visitor = await openAsVisitor(browser, link)
  const cards = visitor.locator('main > ul > li')
  await expect(cards).toHaveCount(24)
  await expect(visitor.getByRole('group', { name: t(listText('label')) })).toHaveCount(0)
  await button(visitor, listText('showMore')).scrollIntoViewIfNeeded()
  await expect(cards).toHaveCount(29)

  // Only what is in the collection can be released.
  const box = (text: string) => page.getByRole('checkbox', { name: text })
  const save = button(page, listText('save'))
  await expect(save).toBeDisabled()
  await page.getByRole('switch', { name: t(listText('manufacturer')) }).click()
  await box(lamps).check()
  await box(tools).check()
  await box(tagNames[0]).check()
  await expect(box(tagNames[1])).not.toBeChecked()
  await expectFitsOnPhone(page)
  await save.click()
  await expect(save).toBeDisabled()
  await expect(box(tagNames[0])).toBeChecked()

  const [answer] = await Promise.all([visitor.waitForResponse((response) => /\/api\/collections\/public\/[^/]+\/$/.test(response.url())), visitor.reload()])
  const body = await answer.text()
  expect(body).not.toContain('internal')
  // The saw is only in the kit, so nothing but its name is public.
  expect(body).toContain(saw)
  expect(body).not.toContain('Disston')

  const list = (key: string) => visitor.getByRole('combobox', { name: t(listText(key)) })
  const option = (text: string) => visitor.getByRole('option', { name: text })
  await list('manufacturer').click()
  await expect(visitor.getByRole('option').filter({ hasText: /hue/i })).toHaveCount(1)
  await option('Hue').click()
  await option('Ikea').click()
  await visitor.keyboard.press('Escape')
  await expect(cards).toHaveCount(3)
  await expectNoSidewaysScrolling(visitor)
  await takeScreenshot(visitor)
  await look(visitor, 'public-collection-filters')

  // A request survives the filters.
  await visitor.getByRole('button', { name: t('collections.requests.askFor', { name: name('strip') }), exact: true }).click()
  await button(visitor, 'collections.requests.chooseMore').click()
  await visitor.getByRole('button', { name: tagNames[0] }).click()
  await expect(cards).toHaveCount(2)
  await expect(visitor.getByText(t('collections.requests.chosen_one', { count: 1 }))).toBeVisible()
  const filtered = visitor.url()
  const other = await openAsVisitor(browser, filtered)
  await expect(other.locator('main > ul > li')).toHaveCount(2)
  await button(visitor, listText('reset')).click()
  await expect(cards).toHaveCount(24)

  // A kit is found by its article on the page, and the search looks at released names too.
  await list('manufacturer').click()
  await option('Bessey').click()
  await visitor.keyboard.press('Escape')
  await expect(cards).toHaveCount(2)
  await expect(cards.getByText(kit, { exact: true })).toHaveCount(1)
  await button(visitor, listText('reset')).click()
  const search = visitor.getByRole('searchbox', { name: t('collections.public.search') })
  await search.fill(`ikea ${stamp}`)
  await expect(cards).toHaveCount(1)
  await expect(cards).toContainText(name('shade'))
  await search.fill(saw)
  await expect(cards).toHaveCount(1)
  await expect(cards).toContainText(kit)
})

test('visitors see the photos of an entry that members made public', async ({ page, browser }) => {
  test.setTimeout(60_000)
  const stamp = Date.now()
  const name = `Accordion ${stamp}`
  const uuid = await create(page, 'entries', { name, type: 'article', quantity: 1 })
  await createCollection(page, `Music ${stamp}`, [name])
  created.push(`/api/collections/${collectionUuid(page)}/`)
  await page.goto(`/app/articles/${uuid}`)
  await page.locator('form input[type=file]').first().setInputFiles(await picture(page, 'main.jpg', 'black'))
  await page.locator('button[form=article-details-form]').click()
  await expect(page).not.toHaveURL(new RegExp(uuid))
  await page.goto(`/app/articles/${uuid}`)
  await addPhotos(page, ['firebrick', 'seagreen'])
  // Members choose the photos as soon as the article is in a public collection.
  const card = page.locator(`section[aria-labelledby="collections-${uuid}"]`)
  const picker = card.getByRole('group', { name: t('publicPhotos.title'), exact: true })
  await expect(card.getByRole('checkbox').first()).toBeVisible()
  await expect(picker).toHaveCount(0)
  await page.goto(created.at(-1)!.replace('/api/', '/app/').replace(/\/$/, ''))
  const link = await publish(page)

  const visitor = await openAsVisitor(browser, link)
  const viewer = visitor.getByRole('dialog')
  await button(visitor, listText('openPhotos_one'), { name, count: 1 }).click()
  await expect(viewer.getByRole('img')).toHaveJSProperty('naturalWidth', 1200)
  await visitor.keyboard.press('Escape')
  await expect(viewer).toHaveCount(0)

  await page.goto(`/app/articles/${uuid}`)
  const toggle = picker.getByRole('button', { name: t('publicPhotos.toggle', { number: 2 }) })
  await toggle.click()
  await expect(toggle).toHaveAttribute('aria-pressed', 'true')
  await visitor.reload()
  await button(visitor, listText('openPhotos_other'), { name, count: 2 }).click()
  const tiles = viewer.getByRole('listitem').getByRole('button')
  await expect(tiles).toHaveCount(2)
  await expect(tiles.last().locator('img')).toHaveJSProperty('naturalWidth', 480)
  await takeScreenshot(visitor)
  await tiles.last().click()
  await expect(viewer.getByText(t('photoViewer.position', { number: 2, count: 2 }), { exact: true })).toBeVisible()
  await expect(viewer.getByRole('img')).toHaveJSProperty('naturalWidth', 1200)
})
