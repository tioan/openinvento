// The lists of a collection behind one set of buttons: entries, kits, collections.
import { expect, test, type Page } from '@playwright/test'
import { has, hasText, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { collectionList, expectFitsOnPhone, look, showCollection, type CollectionList } from './helpers.ts'

test.skip(!has('modules/collections/CollectionsBelow.tsx'), 'no nested collections')
test.skip(!hasText('collections.lists.label'), 'the page of a collection shows all its lists at once')

// As many levels as nested collections can have, see MAX_LEVELS in modules/collections/tree.ts.
const LEVELS = 5

const pressed = (page: Page, list: CollectionList) => expect(collectionList(page, list)).toHaveAttribute('aria-pressed', 'true')
const rows = (page: Page, list: CollectionList) => collectionList(page, list).locator('span.tabular-nums')
const heading = (page: Page, key: string) => page.getByRole('heading', { name: t(key), exact: true, level: 2 })
const title = (page: Page, name: string) => page.getByRole('heading', { name, exact: true, level: 1 })
const address = (uuid: string, view?: CollectionList) => new RegExp(`/app/collections/${uuid}${view ? `\\?view=${view}` : ''}$`)

test('the page of a collection shows one list at a time, with the number of its rows', async ({ page }) => {
  test.skip(!has('modules/collections/KitsSection.tsx'), 'no kits in collections')
  test.setTimeout(60_000)
  await page.goto('/app/areas')
  const made = new Fixtures(page, (await selectedInventory(page)).uuid)
  let kit: number | null = null
  try {
    const lamp = await made.entry('Lists lamp')
    const rope = await made.entry('Lists rope')
    const tag = await made.create('tags', { name: 'Lists tag', color: '#16a34a' })
    const above = await made.create('collections', { name: 'Lists above', description: '' })
    const below = await made.create('collections', { name: 'Lists below', description: '', parent: above })
    await call(page, 'POST', `/api/collections/${above}/entries/`, { entries: [lamp, rope] })
    await call(page, 'PATCH', `/api/collections/${above}/`, { rule_tags: [tag] })
    kit = (await call(page, 'POST', '/api/loans/kits/', { inventory: made.inventory, name: 'Lists kit', items: [{ entry: lamp, quantity: 1 }] })).id
    await call(page, 'POST', `/api/collections/${below}/kits/`, { kits: [kit] })

    await page.goto(`/app/collections/${above}`)
    await pressed(page, 'entries')
    await expect(rows(page, 'entries')).toHaveText('2')
    // The kit of the collection below shows here as well.
    await expect(rows(page, 'kits')).toHaveText('1')
    await expect(rows(page, 'collections')).toHaveText('1')
    // The pressed button says which list this is: its heading is only read out.
    await expect(heading(page, 'collections.entries')).toHaveClass(/sr-only/)
    const entries = page.getByRole('region', { name: t('collections.entries'), exact: true })
    await expect(entries.getByRole('link', { name: 'Lists lamp' })).toBeVisible()
    // The note about the tags says where entries come from, so it is part of their list.
    await expect(entries.getByTestId('collection-rule')).toContainText('Lists tag')
    await expectFitsOnPhone(page)
    await look(page, 'collection-entries')

    await showCollection(page, 'kits')
    await pressed(page, 'kits')
    await expect(page).toHaveURL(address(above, 'kits'))
    await expect(heading(page, 'collections.kits.title')).toHaveClass(/sr-only/)
    await expect(heading(page, 'collections.entries')).toHaveCount(0)
    await expect(page.getByTestId('collection-rule')).toHaveCount(0)
    const kitRow = page.getByRole('main').getByRole('listitem').filter({ hasText: 'Lists kit' })
    await expect(kitRow).toContainText('Lists lamp')
    await expectFitsOnPhone(page)
    await look(page, 'collection-kits')

    await page.reload()
    await pressed(page, 'kits')
    await expect(kitRow).toBeVisible()

    // The kit comes from the collection below: its link opens the kits there, and the way back the kits here.
    await kitRow.getByRole('link', { name: t('collections.fromCollection', { name: 'Lists below' }) }).click()
    await expect(title(page, 'Lists below')).toBeVisible()
    await pressed(page, 'kits')
    await expect(page).toHaveURL(address(below, 'kits'))
    await page.goBack()
    await expect(title(page, 'Lists above')).toBeVisible()
    await pressed(page, 'kits')

    await showCollection(page, 'collections')
    await pressed(page, 'collections')
    await expect(page).toHaveURL(address(above, 'collections'))
    await expect(heading(page, 'collections.below.title')).toHaveClass(/sr-only/)
    await expect(page.getByTestId('collections-below').getByRole('link', { name: 'Lists below' })).toBeVisible()
    await expect(kitRow).toHaveCount(0)
    await expectFitsOnPhone(page)
    await look(page, 'collection-collections')

    await showCollection(page, 'entries')
    await pressed(page, 'entries')
    await expect(page).toHaveURL(address(above))
    // Choosing added no steps: the way back leads to the page before the collection.
    await page.goBack()
    await expect(page).toHaveURL(/\/app\/areas$/)
  } finally {
    // The kit first: it holds one of the entries.
    if (kit !== null) await call(page, 'DELETE', `/api/loans/kits/${kit}/`)
    await made.remove()
  }
})

test('a list that is not offered opens the entries', async ({ page }) => {
  await page.goto('/app/areas')
  const made = new Fixtures(page, (await selectedInventory(page)).uuid)
  try {
    let deepest: string | undefined
    for (let level = 1; level <= LEVELS; level += 1) {
      deepest = await made.create('collections', { name: `Lists level ${level}`, description: '', ...(deepest ? { parent: deepest } : {}) })
    }
    // Nothing can be part of the deepest collection, so it has no list of collections.
    await page.goto(`/app/collections/${deepest}?view=collections`)
    await expect(title(page, `Lists level ${LEVELS}`)).toBeVisible()
    await pressed(page, 'entries')
    await expect(collectionList(page, 'collections')).toHaveCount(0)
    await expect(heading(page, 'collections.entries')).toHaveCount(1)
    // A page with one list keeps its button. Kits are offered while the inventory has some that can be added.
    const kits: unknown[] = await call(page, 'GET', `/api/collections/${deepest}/kits/candidates/`)
    await expect(page.getByRole('group', { name: t('collections.lists.label'), exact: true }).getByRole('button')).toHaveCount(kits.length > 0 ? 2 : 1)

    await page.goto(`/app/collections/${deepest}?view=nothing`)
    await pressed(page, 'entries')
  } finally {
    await made.remove()
  }
})
