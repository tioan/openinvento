import { expect, test, type Page } from '@playwright/test'
import { t } from '../support.ts'
import { button, createKit, expectFitsOnPhone, expectNoSidewaysScrolling, hasOne, listText, look, offerKit, openAsVisitor, publicLinkField, salesSettings, takeScreenshot } from './helpers.ts'

test.skip(!hasOne('modules/sales/OfferFilters.tsx', 'src/components/filtered-list/FilterFields.tsx'), 'the sales page has no filters')

/** Call the API with the session of the page. */
async function call(page: Page, method: string, url: string, data?: object) {
  const token = (await page.context().cookies()).find((cookie) => cookie.name === 'csrftoken')?.value ?? ''
  const response = await page.request.fetch(url, { method, data, headers: { 'X-CSRFToken': token, Referer: page.url() } })
  expect(response.ok(), `${method} ${url}: ${response.status()} ${await response.text()}`).toBe(true)
  return response.status() === 204 ? null : response.json()
}

const created: string[] = []

test.afterEach(async ({ page }) => {
  await page.goto(salesSettings)
  const pageSwitch = page.getByRole('switch', { name: t('sales.public.enable') })
  await expect(pageSwitch).toBeVisible()
  if (await pageSwitch.isChecked()) await pageSwitch.click()
  await expect(publicLinkField(page)).toHaveCount(0)
  for (const url of created.splice(0).reverse()) await call(page, 'DELETE', url)
})

test('the owner releases filters, and visitors combine them', async ({ page, browser }) => {
  test.setTimeout(90_000)
  const stamp = Date.now()
  const kit = `Bench ${stamp}`
  const { clamp, saw } = await createKit(page, kit)
  await offerKit(page, kit)
  const inventories = await call(page, 'GET', '/api/inventories/')
  const inventory = (inventories.results ?? inventories)[0].uuid
  const create = async (kind: string, data: object) => {
    const made = await call(page, 'POST', `/api/${kind}/`, { inventory, ...data })
    created.push(`/api/${kind}/${made.uuid}/`)
    return made.uuid as string
  }
  const [lamps, tools] = [`Lamps ${stamp}`, `Tools ${stamp}`]
  const types: Record<string, string> = { [lamps]: await create('article-categories', { name: lamps }), [tools]: await create('article-categories', { name: tools }) }
  // In the order of the page: by name. The internal one is never released.
  const tagNames = [`Tag a ${stamp}`, `Tag b ${stamp}`, `Tag c ${stamp}`, `Tag d internal ${stamp}`]
  const tags = []
  for (const name of tagNames) tags.push(await create('tags', { name, color: '#6b7280' }))
  const fields = await call(page, 'GET', `/api/category-fields/?inventory=${inventory}`)
  const field = (fields.results ?? fields).find((other: { key: string; category: string | null }) => other.key === 'manufacturer' && !other.category).uuid
  const describe = (type: string, manufacturer: string, chosen: string[]) => ({
    category: types[type], tags: chosen, field_values_input: manufacturer ? [{ field, value: manufacturer }] : [],
  })
  const name = (what: string) => `Aa ${what} ${stamp}`
  for (const [what, type, manufacturer, chosen] of [
    ['bulb', lamps, 'Hue', [tags[0], tags[3]]], ['strip', lamps, 'HUE', []], ['shade', lamps, 'Ikea', [tags[0], tags[1]]],
    ['saw', tools, 'Ikea', []], ['nail', tools, '', []],
  ] as const) {
    const entry = await create('entries', { name: name(what), type: 'article', quantity: 1 })
    await call(page, 'PATCH', `/api/entries/${entry}/`, describe(type, manufacturer, [...chosen]))
    await call(page, 'PUT', `/api/sales/entries/${entry}/`, { price: null })
  }
  const { items } = (await call(page, 'GET', `/api/sales/inventories/${inventory}/kits/`)).find((other: { name: string }) => other.name === kit)
  for (const [article, manufacturer] of [[clamp, 'Bessey'], [saw, 'Disston']]) {
    const entry = items.find((item: { entry_name: string }) => item.entry_name === article).entry
    await call(page, 'PATCH', `/api/entries/${entry}/`, describe(tools, manufacturer, []))
    await call(page, 'PUT', `/api/sales/entries/${entry}/`, { price: null })
  }

  // Members filter by everything, before anything is released.
  await page.goto('/app/sales')
  const rows = page.locator('section[aria-labelledby=sales-offers] > ul > li').filter({ hasText: String(stamp) })
  await expect(rows).toHaveCount(7)
  const memberList = page.getByRole('combobox', { name: t(listText('manufacturer')) })
  if (await memberList.count()) {
    await memberList.click()
    await page.getByRole('option', { name: 'Hue' }).click()
    await page.keyboard.press('Escape')
    await expect(rows).toHaveCount(2)
    await page.getByRole('button', { name: tagNames[3] }).click()
    await expect(rows).toHaveCount(1)
    await expect(rows).toContainText(name('bulb'))
    await expectFitsOnPhone(page)
    // Still there on the way back from the article.
    await rows.getByRole('link', { name: name('bulb') }).click()
    await expect(page).toHaveURL(/articles/)
    await page.goBack()
    await expect(rows).toHaveCount(1)
    await button(page, listText('reset')).click()
    await expect(rows).toHaveCount(7)
  }
  await page.goto(salesSettings)
  await page.getByRole('switch', { name: t('sales.public.enable') }).click()
  await page.getByRole('dialog').getByRole('button', { name: t('sales.public.confirm'), exact: true }).click()
  const link = await publicLinkField(page).inputValue()
  const requests = page.getByRole('switch', { name: t('sales.requests.enable') })
  if (!await requests.isChecked()) await requests.click()
  await expect(requests).toBeChecked()

  // Nothing is released yet.
  const visitor = await openAsVisitor(browser, link)
  const cards = visitor.locator('main section h3')
  const mine = cards.filter({ hasText: String(stamp) })
  await expect(mine).toHaveCount(8)
  await expect(visitor.getByRole('group', { name: t(listText('label')) })).toHaveCount(0)

  const box = (text: string) => page.getByRole('checkbox', { name: text })
  const save = button(page, listText('save'))
  await expect(save).toBeDisabled()
  await page.getByRole('switch', { name: t(listText('manufacturer')) }).click()
  await box(lamps).check()
  await box(tools).check()
  // The first one, then the third one with Shift: also the one between them.
  await box(tagNames[0]).click()
  await box(tagNames[2]).click({ modifiers: ['Shift'] })
  await expect(box(tagNames[1])).toBeChecked()
  await expect(box(tagNames[3])).not.toBeChecked()
  // The same takes them back.
  await box(tagNames[0]).click({ modifiers: ['Shift'] })
  await expect(box(tagNames[1])).not.toBeChecked()
  await box(tagNames[2]).click({ modifiers: ['Shift'] })
  await expect(box(tagNames[1])).toBeChecked()
  await expectFitsOnPhone(page)
  await save.click()
  await expect(save).toBeDisabled()
  await expect(box(tagNames[2])).toBeChecked()

  const [answer] = await Promise.all([visitor.waitForResponse((response) => /\/api\/sales\/public\/[^/]+\/$/.test(response.url())), visitor.reload()])
  expect(await answer.text()).not.toContain('internal')
  const list = (key: string) => visitor.getByRole('combobox', { name: t(listText(key)) })
  const option = (text: string) => visitor.getByRole('option', { name: text })
  await expect(list('manufacturer')).toContainText(t(listText('all')))
  await list('manufacturer').click()
  // Two spellings of one manufacturer.
  await expect(visitor.getByRole('option').filter({ hasText: /hue/i })).toHaveCount(1)
  await expect(visitor.getByRole('option').last()).toContainText(t(listText('none')))
  await takeScreenshot(visitor)
  await option('Hue').click()
  await option('Ikea').click()
  await visitor.keyboard.press('Escape')
  await expect(mine).toHaveCount(4)
  await expect(list('manufacturer')).toContainText(t(listText('addMore')))
  await expectNoSidewaysScrolling(visitor)
  await takeScreenshot(visitor)

  // A request survives the filters.
  await visitor.getByRole('button', { name: t('sales.requests.interestedIn', { name: name('saw') }), exact: true }).click()
  await button(visitor, 'sales.requests.chooseMore').click()

  // Together with the product type, by keyboard.
  await list('type').focus()
  await visitor.keyboard.press('Enter')
  await expect(option(lamps)).toContainText('(3)')
  await expect(option(tools)).toContainText('(1)')
  await option(lamps).click()
  await visitor.keyboard.press('Escape')
  await expect(mine).toHaveCount(3)
  const tag = (number: number) => visitor.getByRole('button', { name: tagNames[number] })
  await expect(tag(0)).toContainText('(2)')
  await look(visitor, 'public-sales-filters')
  await expect(tag(2)).toHaveCount(0)
  await tag(0).click()
  await expect(mine).toHaveCount(2)
  await tag(1).click()
  await expect(mine).toHaveText([name('shade')])
  await expect(visitor.getByText(t(listText('found_one'), { count: 1 }), { exact: true })).toBeVisible()
  await expect(visitor.getByText(t('sales.requests.chosen_one', { count: 1 }))).toBeVisible()

  // The address opens the same, on another device too.
  const filtered = visitor.url()
  expect(new URL(filtered).searchParams.getAll('manufacturer').map((value) => value.toLowerCase())).toEqual(['hue', 'ikea'])
  const other = await openAsVisitor(browser, filtered)
  await expect(other.locator('main section h3')).toHaveText([name('shade')])
  await other.setViewportSize({ width: 1280, height: 800 })
  await takeScreenshot(other)
  await visitor.goBack()
  await expect(mine).toHaveCount(2)

  // Taking one back keeps the focus at the list.
  await visitor.getByRole('button', { name: t(listText('remove'), { name: 'Ikea' }) }).click()
  await expect(list('manufacturer')).toBeFocused()
  await expect(mine).toHaveText([name('bulb')])
  await button(visitor, listText('reset')).click()
  await expect(mine).toHaveCount(8)
  await expect(visitor).toHaveURL(link)

  // A kit is found by its articles, and the search looks at released names too.
  await list('manufacturer').click()
  await option('Bessey').click()
  await visitor.keyboard.press('Escape')
  await expect(mine).toHaveText([kit, clamp])
  // The kit links to an article that the filter hides, so the link switches it off.
  await visitor.getByRole('link', { name: saw, exact: true }).click()
  await expect(visitor.getByRole('heading', { name: saw, exact: true })).toBeInViewport()
  await expect(button(visitor, listText('reset'))).toHaveCount(0)
  const search = visitor.getByRole('searchbox', { name: t('sales.search') })
  if (await search.count()) {
    await search.fill(`bessey ${stamp}`)
    await expect(mine).toHaveText([kit, clamp])
    await search.fill('')
  }

  // An empty value is "Not specified". An unknown one is ignored.
  await visitor.goto(`${link}?type=${encodeURIComponent(tools)}&manufacturer=&manufacturer=bessey`)
  await expect(mine).toHaveText([kit, name('nail'), clamp])
  await visitor.goto(`${link}?manufacturer=Nobody&tag=${encodeURIComponent(tagNames[3])}`)
  await expect(mine).toHaveCount(8)
  await expect(button(visitor, listText('reset'))).toHaveCount(0)
})
