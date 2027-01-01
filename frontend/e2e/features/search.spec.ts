import { readFileSync } from 'node:fs'
import { expect, test, type Page } from '@playwright/test'
import { day, has, hasText, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { answerQuestions, button, expectFitsOnPhone, look, picture } from './helpers.ts'

test.skip(!hasText('search.allInventories'), 'the search has no filters')

let fixtures: Fixtures
const stamp = () => String(Date.now())

test.beforeEach(async ({ page }) => {
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  fixtures = new Fixtures(page, (await selectedInventory(page)).uuid)
})
test.afterEach(() => fixtures.remove())

// The switch had texts of its own before the gallery.
const TABLE = hasText('inventory.view.table') ? 'inventory.view.table' : 'search.table.table'

const results = (page: Page) => page.getByRole('main').getByRole('heading', { level: 3 })
const chip = (page: Page, name: string) => page.getByRole('main').getByRole('button', { name, exact: true })

async function search(page: Page, text: string) {
  await page.getByRole('searchbox').fill(text)
  await page.locator('main form button[type=submit]').click()
}

async function choose(page: Page, list: string, option: string) {
  await page.getByRole('main').getByRole('combobox', { name: new RegExp(`^${list}`) }).click()
  await page.getByRole('option', { name: option }).click()
  await page.keyboard.press('Escape')
}

test('find entries of all types by words in any order', async ({ page }) => {
  const id = stamp()
  const area = await fixtures.entry(`Müller Werkstatt ${id}`, { type: 'area' })
  const shelf = await fixtures.entry(`Shelf ${id}`, { type: 'shelf', parent: area })
  await fixtures.entry(`Box ${id}`, { type: 'box', parent: shelf })
  const article = await fixtures.entry(`Drill ${id}`, { description: 'Green, from Müller' })

  await page.goto('/app/search')
  await search(page, `${id} mueller`)
  await expect(results(page)).toHaveText([`Müller Werkstatt ${id}`, `Drill ${id}`])
  await expect(page).toHaveURL(new RegExp(`q=${id}\\+mueller&inventory=`))
  await search(page, id)
  await expect(results(page)).toHaveText([`Box ${id}`, `Drill ${id}`, `Müller Werkstatt ${id}`, `Shelf ${id}`])

  await results(page).filter({ hasText: 'Shelf' }).click()
  await expect(page).toHaveURL(new RegExp(`/app/shelves/${shelf}$`))
  await page.goBack()
  await results(page).filter({ hasText: 'Drill' }).click()
  await expect(page).toHaveURL(new RegExp(`/app/articles/${article}$`))
  await page.goBack()
  await search(page, `nothing ${id}`)
  await expect(page.getByText(t('search.empty'))).toBeVisible()
})

test('filter with and without a text, and share the address', async ({ page, browser }) => {
  const id = stamp()
  const tools = await fixtures.create('article-categories', { name: `Tools ${id}` })
  const toys = await fixtures.create('article-categories', { name: `Toys ${id}` })
  const loud = await fixtures.create('tags', { name: `Loud ${id}`, color: '#ff0000' })
  const garden = await fixtures.create('tags', { name: `Garden ${id}`, color: '#00ff00' })
  await fixtures.entry(`Drill ${id}`, { category: tools, tags: [loud, garden], manufacturer: `Bosch ${id}` })
  await fixtures.entry(`Saw ${id}`, { category: tools, tags: [loud], manufacturer: `BOSCH ${id}` })
  await fixtures.entry(`Train ${id}`, { category: toys, tags: [loud] })

  await page.goto('/app/search')
  await choose(page, t('search.category'), `Tools ${id} (2)`)
  await expect(results(page)).toHaveText([`Drill ${id}`, `Saw ${id}`])
  await expect(page.getByRole('status').filter({ hasText: t('filteredList.found_other', { count: 2 }) })).toBeVisible()
  await choose(page, t('search.category'), `Toys ${id} (1)`)
  await expect(results(page)).toHaveCount(3)
  await chip(page, `Garden ${id} (1)`).click()
  await expect(results(page)).toHaveText([`Drill ${id}`])
  await expect(chip(page, `Garden ${id} (1)`)).toHaveAttribute('aria-pressed', 'true')
  await expectFitsOnPhone(page)

  // The address has everything, also for somebody else.
  const context = await browser.newContext({ storageState: await page.context().storageState() })
  const other = await context.newPage()
  await other.goto(page.url())
  await expect(results(other)).toHaveText([`Drill ${id}`])
  await context.close()

  await page.goBack()
  await expect(results(page)).toHaveCount(3)
  await button(page, 'filteredList.reset').click()
  await expect(page.getByText(`(3)`).first()).toBeVisible()
  await expect(page).not.toHaveURL(/type=|tag=/)
  await choose(page, t('filteredList.manufacturer'), `(2)`)
  await expect(results(page)).toHaveText([`Drill ${id}`, `Saw ${id}`])
})

test('search all inventories and open a result of another one', async ({ page }) => {
  const id = stamp()
  const inventory = await call(page, 'POST', '/api/inventories/', { name: `Club ${id}` })
  const club = new Fixtures(page, inventory.uuid)
  await club.entry(`Tent ${id}`, { type: 'area' })
  await fixtures.entry(`Tent at home ${id}`)

  await page.goto(`/app/search?q=${id}`)
  await expect(results(page)).toHaveText([`Tent at home ${id}`])
  await page.getByRole('main').getByLabel(t('search.inventory'), { exact: true }).selectOption({ label: t('search.allInventories') })
  await expect(results(page)).toHaveCount(2)
  await expect(page.getByText(`Club ${id}`).last()).toBeVisible()
  await results(page).filter({ hasText: `Tent ${id}` }).click()
  await expect(page.getByRole('heading', { name: `Tent ${id}`, level: 1 })).toBeVisible()
  await page.evaluate((home) => {
    for (const [key, value] of Object.entries(localStorage)) if (/^[0-9a-f-]{36}$/.test(value)) localStorage.setItem(key, home)
  }, fixtures.inventory)
  await club.remove()
})

test('load more results while scrolling', async ({ page }) => {
  const id = stamp()
  for (let number = 1; number <= 30; number++) await fixtures.entry(`Screw ${String(number).padStart(2, '0')} ${id}`)
  await page.goto(`/app/search?q=${id}`)
  await expect(results(page).first()).toBeVisible()
  await results(page).last().scrollIntoViewIfNeeded()
  await expect(results(page)).toHaveCount(30)
  await expect(results(page).last()).toHaveText(`Screw 30 ${id}`)
})

test.describe('in lists', () => {
  test.skip(!has('src/components/inventory/shared/EntryListFilter.tsx'), 'the lists have no filters')

  // The label alone or with a number. In German, the button that resets the filters begins with the same word.
  const listFilter = (page: Page) => page.getByRole('main').getByRole('button', { name: new RegExp(`^${t('filteredList.label')}( \\(\\d+\\))?$`) })

  test('filter an area and still see where things are', async ({ page }) => {
    const id = stamp()
    const area = await fixtures.entry(`Shed ${id}`, { type: 'area' })
    const shelf = await fixtures.entry(`Shelf ${id}`, { type: 'shelf', parent: area })
    const emptyShelf = await fixtures.entry(`Empty shelf ${id}`, { type: 'shelf', parent: area })
    const box = await fixtures.entry(`Box ${id}`, { type: 'box', parent: shelf })
    const loud = await fixtures.create('tags', { name: `Loud ${id}`, color: '#ff0000' })
    const tools = await fixtures.create('article-categories', { name: `Tools ${id}` })
    await fixtures.entry(`Drill ${id}`, { parent: box, tags: [loud], category: tools, manufacturer: `Müller ${id}` })
    await fixtures.entry(`Saw ${id}`, { parent: area, tags: [loud] })
    for (let number = 1; number <= 8; number++) await fixtures.entry(`Screw ${number} ${id}`, { parent: emptyShelf })

    await page.goto(`/app/areas/${area}`)
    const headings = page.getByRole('main').getByRole('heading', { level: 3 })
    await expect(headings).toHaveCount(10)
    await expect(listFilter(page)).toHaveAttribute('aria-expanded', 'false')
    await page.getByRole('searchbox').fill('mueller drill')
    // The drill is in the box, which the page of the area shows.
    await expect(headings).toHaveText([`Box ${id}`])
    await expect(page.getByText(`Empty shelf ${id}`)).toHaveCount(0)
    await page.getByRole('searchbox').fill('')
    await listFilter(page).click()
    await chip(page, `Loud ${id} (2)`).click()
    await expect(headings).toHaveText([`Saw ${id}`, `Box ${id}`])
    await expect(listFilter(page)).toHaveText(`${t('filteredList.label')} (1)`)
    await expectFitsOnPhone(page)
    await look(page, 'search-filters')
    await choose(page, t('search.category'), `Tools ${id} (1)`)
    await expect(headings).toHaveText([`Box ${id}`])

    // It is still there after going back.
    await headings.first().click()
    await expect(page.getByRole('heading', { name: `Drill ${id}` })).toBeVisible()
    // One article is too few for a search field.
    await expect(page.getByRole('searchbox')).toHaveCount(0)
    await page.goBack()
    await expect(headings).toHaveText([`Box ${id}`])
    await page.getByRole('searchbox').fill('nothing')
    await expect(page.getByText(t('search.empty'))).toBeVisible()
  })

  test('the page of a shelf filters and selects like that of a box', async ({ page }) => {
    test.skip(!has('src/routes/inventory/shelf-page.tsx'), 'shelves have no page')
    const id = stamp()
    const area = await fixtures.entry(`Shed ${id}`, { type: 'area' })
    const shelf = await fixtures.entry(`Shelf ${id}`, { type: 'shelf', parent: area })
    const box = await fixtures.entry(`Box ${id}`, { type: 'box', parent: shelf })
    await fixtures.entry(`Inner box ${id}`, { type: 'box', parent: box })
    await fixtures.entry(`Drill ${id}`, { parent: box })
    // With what is in the box twelve entries, enough for a search field.
    for (let number = 1; number <= 9; number++) await fixtures.entry(`Screw ${number} ${id}`, { parent: shelf })

    await page.goto(`/app/shelves/${shelf}`)
    const headings = page.getByRole('main').getByRole('heading', { level: 3 })
    await expect(headings).toHaveCount(10)
    await expect(page.getByRole('article').filter({ hasText: `Box ${id}` }))
      .toContainText(`${t('areas.detail.summaryBoxes_one', { count: 1 })} · ${t('areas.detail.articleCount_one', { count: 1 })}`)
    // The drill is in the box, which stays to show where it is.
    await page.getByRole('searchbox').fill('drill')
    await expect(headings).toHaveText([`Box ${id}`])
    await page.getByRole('searchbox').fill('nothing')
    await expect(page.getByText(t('search.empty'))).toBeVisible()
    await page.getByRole('searchbox').fill('')
    await page.getByRole('button', { name: t('inventory.selection.start'), exact: true }).click()
    await expect(page.getByRole('main').getByRole('checkbox')).toHaveCount(10)
    await expectFitsOnPhone(page)
  })

  test('filter a box with boxes inside it', async ({ page }) => {
    test.skip(!has('src/utils/boxes.ts'), 'no boxes inside boxes')
    const id = stamp()
    const area = await fixtures.entry(`Cellar ${id}`, { type: 'area' })
    const outer = await fixtures.entry(`Outer ${id}`, { type: 'box', parent: area })
    const inner = await fixtures.entry(`Inner ${id}`, { type: 'box', parent: outer })
    const deepest = await fixtures.entry(`Deepest ${id}`, { type: 'box', parent: inner })
    await fixtures.entry(`Empty ${id}`, { type: 'box', parent: outer })
    await fixtures.entry(`Drill ${id}`, { parent: deepest })
    await fixtures.entry(`Hammer ${id}`, { parent: outer })
    for (let number = 1; number <= 8; number++) await fixtures.entry(`Screw ${number} ${id}`, { parent: outer })

    await page.goto(`/app/boxes/${outer}`)
    const headings = page.getByRole('main').getByRole('heading', { level: 3 })
    // Two boxes and nine articles are directly in it.
    await expect(headings).toHaveCount(11)
    // What is deeper inside shows the box to open.
    await page.getByRole('searchbox').fill('drill')
    await expect(headings).toHaveText([`Inner ${id}`])
    await page.getByRole('searchbox').fill('hammer')
    await expect(headings).toHaveText([`Hammer ${id}`])
    // The box itself is not part of its contents.
    await page.getByRole('searchbox').fill('outer')
    await expect(page.getByText(t('search.empty'))).toBeVisible()

    // The page of the area only shows the outer box for it.
    await page.goto(`/app/areas/${area}?q=drill`)
    await expect(headings).toHaveText([`Outer ${id}`])
  })

  test('filter a box and the areas', async ({ page }) => {
    const id = stamp()
    const area = await fixtures.entry(`Shed ${id}`, { type: 'area' })
    const box = await fixtures.entry(`Box ${id}`, { type: 'box', parent: area })
    for (let number = 1; number <= 12; number++) {
      await fixtures.entry(`Lamp ${number} ${id}`, { parent: box, ...(number < 4 ? { manufacturer: 'Hue' } : {}) })
      await fixtures.entry(`Loose ${number} ${id}`)
    }
    await page.goto(`/app/boxes/${box}`)
    await listFilter(page).click()
    await choose(page, t('filteredList.manufacturer'), 'Hue (3)')
    await expect(page.getByRole('main').getByRole('heading', { level: 3 })).toHaveCount(3)

    await page.goto('/app/areas')
    await page.getByRole('searchbox').fill(id)
    await expect(page.getByRole('main').getByRole('heading', { level: 3 })).toHaveCount(13)
    await page.getByRole('searchbox').fill(`shed ${id}`)
    await expect(page.getByRole('main').getByRole('heading', { level: 3 })).toHaveText([`Shed ${id}`])
  })
})

test.describe('more filters', () => {
  test.skip(!hasText('search.more.title'), 'the search has no further filters')

  test('filter by place, stock, fields and loans', async ({ page }) => {
    const id = stamp()
    const area = await fixtures.entry(`Shed ${id}`, { type: 'area' })
    const box = await fixtures.entry(`Box ${id}`, { type: 'box', parent: area })
    const [bought, minimum] = [await fixtures.field('purchase_date'), await fixtures.field('minimum_quantity')]
    const drill = await fixtures.entry(`Drill ${id}`, {
      parent: box, quantity: 1, stock_tracking: true, field_values_input: [{ field: bought, value: day(5) }, { field: minimum, value: 2 }],
    })
    await fixtures.entry(`Saw ${id}`, { parent: area, field_values_input: [{ field: bought, value: day(60) }] })
    await fixtures.entry(`Loose ${id}`)

    await page.goto(`/app/search?q=${id}`)
    await expect(results(page)).toHaveCount(5)
    await button(page, 'search.more.title').click()
    await chip(page, `${t('search.types.article')} (3)`).click()
    await expect(results(page)).toHaveCount(3)
    await page.getByLabel(t('search.more.area'), { exact: true }).selectOption({ label: `Shed ${id}` })
    await expect(results(page)).toHaveText([`Drill ${id}`, `Saw ${id}`])
    await page.getByLabel(t('search.more.addField')).selectOption(hasText('search.more.places.no_box') ? 'field.purchase_date' : 'purchase_date')
    await page.getByLabel(t('search.more.days')).fill('30')
    await page.getByLabel(t('search.more.days')).press('Enter')
    await look(page, 'search-more-filters')
    await expect(results(page)).toHaveText([`Drill ${id}`])
    await expectFitsOnPhone(page)
    await expect(page).toHaveURL(/kind=article.*within=.*field\.purchase_date\.days=30/)

    // The address has all of it.
    await page.reload()
    await expect(results(page)).toHaveText([`Drill ${id}`])
    await expect(page.getByLabel(t('search.more.days'))).toHaveValue('30')
    await button(page, 'filteredList.reset').click()
    await expect(results(page)).toHaveCount(5)
    await page.getByLabel(t('search.more.stock'), { exact: true }).selectOption('low')
    await expect(results(page)).toHaveText([`Drill ${id}`])
    await page.getByLabel(t('search.more.stock'), { exact: true }).selectOption('')

    if (!hasText('loans.title')) return
    const loan = await call(page, 'POST', '/api/loans/', { entry: drill, quantity: 1 })
    await page.reload()
    // Nothing is chosen any more, so the filters are closed again.
    await button(page, 'search.more.title').click()
    await page.getByLabel(t('search.moduleFilters.loan.label'), { exact: true }).selectOption('lent')
    await expect(results(page)).toHaveText([`Drill ${id}`])
    await call(page, 'POST', `/api/loans/${loan.id}/return/`)
  })
})

test.describe('table', () => {
  test.skip(!hasText(TABLE), 'the search has no table')

  test('show, sort and export results as a table', async ({ page }) => {
    const id = stamp()
    const area = await fixtures.entry(`Shed ${id}`, { type: 'area' })
    await fixtures.entry(`Drill ${id}`, { parent: area, quantity: 2, manufacturer: 'Bosch' })
    await fixtures.entry(`Saw ${id}`, { quantity: 10, manufacturer: 'Disston' })
    await page.goto(`/app/search?q=${id}&kind=article`)
    await button(page, TABLE).click()
    const names = page.getByRole('main').getByRole('rowheader')
    await expect(names).toHaveText([`Drill ${id}`, `Saw ${id}`])
    await expect(page.getByRole('cell', { name: `Shed ${id}` })).toBeVisible()

    const heading = (key: string) => page.getByRole('columnheader', { name: t(key), exact: true })
    await heading('search.table.columns.quantity').getByRole('button').click()
    await heading('search.table.columns.quantity').getByRole('button').click()
    await expect(names).toHaveText([`Saw ${id}`, `Drill ${id}`])
    await expect(heading('search.table.columns.quantity')).toHaveAttribute('aria-sort', 'descending')

    await button(page, 'search.table.choose').click()
    await page.getByRole('checkbox', { name: t('inventory.fields.manufacturer'), exact: true }).check()
    await page.getByRole('checkbox', { name: t('search.table.columns.tags'), exact: true }).uncheck()
    await page.keyboard.press('Escape')
    await expect(page.getByRole('cell', { name: 'Disston' })).toBeVisible()
    await expect(heading('search.table.columns.tags')).toHaveCount(0)
    await expectFitsOnPhone(page)

    const waiting = page.waitForEvent('download')
    await button(page, 'search.table.export').click()
    const download = await waiting
    expect(download.suggestedFilename()).toMatch(/^entries-[-\d]+\.csv$/)
    const lines = readFileSync(await download.path(), 'utf8').replace('\ufeff', '').trim().split('\r\n')
    expect(lines).toEqual([
      'name,type,location,category,quantity,field.manufacturer',
      `Saw ${id},article,,,10,Disston`,
      `Drill ${id},article,Shed ${id},,2,Bosch`,
    ])

    // The order and the table are in the address, the columns are kept on this device.
    await page.reload()
    await expect(names).toHaveText([`Saw ${id}`, `Drill ${id}`])
    await expect(page.getByRole('cell', { name: 'Disston' })).toBeVisible()
    await names.first().getByRole('button').click()
    await expect(page.locator('input[name=quantity]')).toHaveValue('10')
  })
})

test.describe('saved filters', () => {
  test.skip(!hasText('search.saved.save'), 'the search has no saved filters')

  test('save a search, open it from the sidebar, rename and delete it', async ({ page }) => {
    const id = stamp()
    await fixtures.entry(`Drill ${id}`)
    await fixtures.entry(`Shed ${id}`, { type: 'area' })
    await page.goto('/app/search')
    // Without a search, there is nothing to save.
    await expect(button(page, TABLE)).toBeVisible()
    await expect(button(page, 'search.saved.save')).toHaveCount(0)
    await page.goto(`/app/search?q=${id}&kind=article&view=table`)
    await button(page, 'search.saved.save').click()
    const dialog = page.getByRole('dialog')
    await dialog.getByRole('textbox').fill(`Mine ${id}`)
    await dialog.getByRole('switch').click()
    await dialog.locator('button[type=submit]').click()
    await expect(dialog).toHaveCount(0)

    await page.goto('/app/areas')
    const link = page.getByRole('link', { name: `Mine ${id}` })
    await link.click()
    await expect(page.getByRole('rowheader')).toHaveText([`Drill ${id}`])
    await expect(page).toHaveURL(/kind=article.*view=table.*inventory=/)

    // The same name replaces the search.
    await page.goto(`/app/search?q=${id}&kind=area`)
    await button(page, 'search.saved.save').click()
    await dialog.getByRole('textbox').fill(`Mine ${id}`)
    await expect(dialog.getByText(t('search.saved.replaces'))).toBeVisible()
    await dialog.locator('button[type=submit]').click()
    await expect(dialog).toHaveCount(0)
    await page.goto('/app/areas')
    await link.click()
    await expect(results(page)).toHaveText([`Shed ${id}`])

    const actions = async (name: string) => {
      await page.getByRole('link', { name }).hover()
      await page.getByRole('button', { name: t('search.saved.actions', { name }) }).click()
    }
    await actions(`Mine ${id}`)
    await page.getByRole('menuitem', { name: t('search.saved.edit') }).click()
    await dialog.getByRole('textbox').fill(`Renamed ${id}`)
    await dialog.locator('button[type=submit]').click()
    await expect(page.getByRole('link', { name: `Renamed ${id}` })).toBeVisible()
    await expect(link).toHaveCount(0)
    await answerQuestions(page)
    await actions(`Renamed ${id}`)
    await page.getByRole('menuitem', { name: t('search.saved.delete') }).click()
    await look(page, 'question-filter')
    await expect(page.getByRole('link', { name: `Renamed ${id}` })).toHaveCount(0)
  })
})

test('find a piece by its serial number and open it', async ({ page }) => {
  test.skip(!hasText('search.serialNumbers'), 'articles have no pieces')
  const id = stamp()
  const radio = await fixtures.entry(`Radio ${id}`, { quantity: 2, stock_tracking: true })
  const { pieces } = await call(page, 'POST', `/api/entries/${radio}/pieces/`, {
    pieces: [{ serial_number: `SN-${id}-A`, note: '' }, { serial_number: `SN-${id}-B`, note: '' }],
  })
  // Together with a word of the name, and without the hyphens.
  await page.goto(`/app/search?q=${encodeURIComponent(`radio sn${id}b`)}`)
  await expect(results(page)).toHaveText([`Radio ${id}`])
  await expect(page.getByRole('main').getByText(`SN-${id}-B`)).toBeVisible()
  await expect(page.getByRole('main').getByText(`SN-${id}-A`)).toHaveCount(0)
  await results(page).first().click()
  const piece = pieces.find((one: { serial_number: string }) => one.serial_number.endsWith('B'))
  await expect(page).toHaveURL(new RegExp(`/app/articles/${radio}\\?piece=${piece.uuid}`))
})

test('filter by collection', async ({ page }) => {
  test.skip(!hasText('search.moduleFilters.collection.label'), 'the search has no filter for collections')
  const id = stamp()
  const drill = await fixtures.entry(`Drill ${id}`)
  await fixtures.entry(`Saw ${id}`)
  const collection = await fixtures.create('collections', { name: `Tools ${id}` })
  await call(page, 'POST', `/api/collections/${collection}/entries/`, { entries: [drill] })
  await page.goto(`/app/search?q=${id}`)
  await expect(results(page)).toHaveCount(2)
  await button(page, 'search.more.title').click()
  await page.getByLabel(t('search.moduleFilters.collection.label'), { exact: true }).selectOption({ label: `Tools ${id}` })
  await expect(results(page)).toHaveText([`Drill ${id}`])
  await expect(page).toHaveURL(new RegExp(`module\\.collection=${collection}`))
})

test('filter by what is missing: a box, tags, a value, and by dates and quantity', async ({ page }) => {
  test.skip(!hasText('search.more.places.no_box'), 'the search has no filter for the place')
  const id = stamp()
  const area = await fixtures.entry(`Shed ${id}`, { type: 'area' })
  const box = await fixtures.entry(`Box ${id}`, { type: 'box', parent: area })
  const bought = await fixtures.field('purchase_date')
  await fixtures.entry(`Drill ${id}`, { parent: box, quantity: 5, field_values_input: [{ field: bought, value: day(0) }] })
  await fixtures.entry(`Saw ${id}`, { parent: area })
  await fixtures.entry(`Loose ${id}`)
  await page.goto(`/app/search?q=${id}&kind=article`)
  await expect(results(page)).toHaveCount(3)

  const place = page.getByLabel(t('search.more.place'), { exact: true })
  await place.selectOption('no_box')
  await expect(results(page)).toHaveText([`Loose ${id}`, `Saw ${id}`])
  await place.selectOption('direct')
  await expect(results(page)).toHaveText([`Saw ${id}`])
  await place.selectOption('none')
  await expect(results(page)).toHaveText([`Loose ${id}`])
  await place.selectOption('')

  const add = page.getByLabel(t('search.more.addField'))
  await add.selectOption('field.purchase_date')
  await button(page, 'search.more.empty').click()
  await expect(results(page)).toHaveText([`Loose ${id}`, `Saw ${id}`])
  await expect(page).toHaveURL(/field\.purchase_date\.empty=true/)
  await button(page, 'search.more.empty').click()
  await expect(results(page)).toHaveCount(3)

  await add.selectOption('quantity')
  const quantity = page.getByRole('group', { name: t('search.more.quantity'), exact: true })
  await quantity.getByLabel(t('search.more.from'), { exact: true }).fill('2')
  await quantity.getByLabel(t('search.more.from'), { exact: true }).press('Enter')
  await expect(results(page)).toHaveText([`Drill ${id}`])
  await add.selectOption('created')
  await page.getByLabel(t('search.more.lastDays')).fill('1')
  await page.getByLabel(t('search.more.lastDays')).press('Enter')
  await expect(page).toHaveURL(/created\.days=1/)
  await expect(results(page)).toHaveText([`Drill ${id}`])
  await expectFitsOnPhone(page)
  await page.reload()
  await expect(quantity.getByLabel(t('search.more.from'), { exact: true })).toHaveValue('2')
  await expect(results(page)).toHaveText([`Drill ${id}`])
})

test.describe('gallery', () => {
  test.skip(!hasText('inventory.view.gallery'), 'there is no gallery')

  const setPhoto = async (page: Page, method: string, url: string, color: string) => {
    const token = (await page.context().cookies()).find((cookie) => cookie.name === 'csrftoken')?.value ?? ''
    const response = await page.request.fetch(url, {
      method, multipart: { image: await picture(page, `${color}.jpg`, color) }, headers: { 'X-CSRFToken': token, Referer: page.url() },
    })
    expect(response.ok(), `${method} ${url}: ${response.status()} ${await response.text()}`).toBe(true)
  }

  test('search results, the same views in the same order, and the photos', async ({ page }) => {
    const id = stamp()
    const area = await fixtures.entry(`Shed ${id}`, { type: 'area' })
    const box = await fixtures.entry(`Box ${id}`, { type: 'box', parent: area })
    const several = await fixtures.entry(`Drill ${id}`, { parent: box })
    const one = await fixtures.entry(`Saw ${id}`, { parent: box })
    await setPhoto(page, 'PATCH', `/api/entries/${several}/`, 'red')
    await setPhoto(page, 'POST', `/api/entries/${several}/photos/`, 'blue')
    await setPhoto(page, 'PATCH', `/api/entries/${one}/`, 'green')

    await page.goto(`/app/search?q=${id}`)
    const views = page.getByRole('group', { name: t('inventory.view.label'), exact: true }).getByRole('button')
    const names = (...keys: string[]) => keys.map((key) => t(`inventory.view.${key}`))
    await expect.poll(() => views.evaluateAll((all) => all.map((one) => one.getAttribute('aria-label')))).toEqual(names('grid', 'list', 'gallery', 'table'))
    await button(page, 'inventory.view.list').click()
    await expect(page).toHaveURL(/view=list/)
    await button(page, 'inventory.view.gallery').click()
    await expect(page).toHaveURL(/view=gallery/)
    const card = (name: string) => page.getByRole('main').getByRole('article').filter({ hasText: `${name} ${id}` }).first()
    await expect(card('Drill')).toContainText(`Shed ${id} / Box ${id}`)
    const photo = card('Drill').locator('img')
    await expect(photo).toHaveAttribute('src', /small=1/)
    await expect.poll(() => photo.evaluate((image) => (image as HTMLImageElement).naturalWidth)).toBeGreaterThan(0)
    await expectFitsOnPhone(page)

    // With the shift key the photos, several as tiles first.
    await card('Drill').locator('img').click({ modifiers: ['Shift'] })
    const viewer = page.getByRole('dialog')
    await expect(viewer.getByRole('listitem')).toHaveCount(2)
    await button(page, 'photoViewer.close').click()
    await expect(viewer).toHaveCount(0)
    await card('Saw').locator('img').click({ modifiers: ['Shift'] })
    await expect(viewer.locator('img')).toHaveCount(1)
    await button(page, 'photoViewer.close').click()
    await expect(viewer).toHaveCount(0)
    await expect(page).toHaveURL(/view=gallery/)
    // Without a shift key, the menu has them too.
    await page.getByRole('button', { name: t('actions.actionsFor', { label: `Saw ${id}` }), exact: true }).click({ force: true })
    await page.getByRole('main').getByRole('button', { name: t('actions.showPhotos'), exact: true }).click()
    await expect(viewer.locator('img')).toHaveCount(1)
    await button(page, 'photoViewer.close').click()
    await expect(viewer).toHaveCount(0)

    await card('Drill').locator('img').click()
    await expect(page).toHaveURL(new RegExp(`/app/articles/${several}`))
  })

  test('areas, boxes and the overview share the chosen view', async ({ page }) => {
    const id = stamp()
    const area = await fixtures.entry(`Shed ${id}`, { type: 'area' })
    const box = await fixtures.entry(`Box ${id}`, { type: 'box', parent: area })
    const inArea = await fixtures.entry(`Drill ${id}`, { parent: area })
    const inBox = await fixtures.entry(`Saw ${id}`, { parent: box })
    const loose = await fixtures.entry(`Loose ${id}`)
    for (const entry of [inArea, inBox, loose]) await setPhoto(page, 'PATCH', `/api/entries/${entry}/`, 'red')
    const width = async (name: string) => (await page.getByRole('article').filter({ hasText: `${name} ${id}` }).first().locator('img').boundingBox())?.width ?? 0

    await page.goto(`/app/areas/${area}`)
    await expect.poll(() => width('Drill')).toBeLessThan(50)
    await button(page, 'inventory.view.gallery').first().click()
    await expect.poll(() => width('Drill')).toBeGreaterThan(100)
    // Dragging doesn't get in the way.
    await page.getByRole('article').filter({ hasText: `Drill ${id}` }).first().locator('img').click({ modifiers: ['Shift'] })
    await expect(page.getByRole('dialog').locator('img')).toHaveCount(1)
    await button(page, 'photoViewer.close').click()
    await expectFitsOnPhone(page)
    await page.goto(`/app/boxes/${box}`)
    await expect.poll(() => width('Saw')).toBeGreaterThan(100)
    await page.goto('/app/areas')
    await expect.poll(() => width('Loose')).toBeGreaterThan(100)
    await button(page, 'inventory.view.grid').click()
    await expect.poll(() => width('Loose')).toBeLessThan(50)
  })
})

test('filter by sales and kits', async ({ page }) => {
  test.skip(!hasText('search.moduleFilters.sale.label'), 'the search has no filter for sales')
  const id = stamp()
  const offered = await fixtures.entry(`Drill ${id}`)
  await fixtures.entry(`Saw ${id}`)
  await call(page, 'PUT', `/api/sales/entries/${offered}/`, { price: null })
  await page.goto(`/app/search?q=${id}`)
  await button(page, 'search.more.title').click()
  const sale = page.getByLabel(t('search.moduleFilters.sale.label'), { exact: true })
  await sale.selectOption('not_offered')
  await expect(results(page)).toHaveText([`Saw ${id}`])
  await sale.selectOption('no_price')
  await expect(results(page)).toHaveText([`Drill ${id}`])
  await expect(page).toHaveURL(/module\.sale=no_price/)
  await page.getByLabel(t('search.moduleFilters.kit.label'), { exact: true }).selectOption('any')
  await expect(page.getByText(t('search.empty'))).toBeVisible()
})
