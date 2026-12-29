import { expect, test } from '@playwright/test'
import { has, t } from '../support.ts'
import { button, createCollection, expectFitsOnPhone, openAsVisitor, pickEntry, publish, showCollection } from './helpers.ts'

test.skip(!has('modules/collections/CollectionsBelow.tsx'), 'no nested collections')

test('a collection shows the entries of the ones below it', async ({ page, browser }) => {
  await createCollection(page, 'All equipment', ['Bicycle pump'])
  const above = page.url()
  const link = await publish(page)

  const below = page.getByTestId('collections-below')
  await showCollection(page, 'collections')
  await below.getByRole('textbox').fill('Workshop equipment')
  await below.getByRole('button', { name: t('collections.below.create') }).click()
  await expect(page.getByRole('heading', { name: 'Workshop equipment', level: 1 })).toBeVisible()
  await expect(page.getByRole('navigation', { name: t('collections.partOf') }).getByRole('link', { name: 'All equipment' })).toBeVisible()
  const child = page.url()

  // The list names the collection above.
  await page.goto('/app/collections')
  await expect(page.getByRole('main').getByRole('link').filter({ hasText: 'Workshop equipment' })).toContainText('All equipment')
  await page.goto(child)
  await pickEntry(page, 'Cordless drill')
  await button(page, 'collections.addEntry').click()
  await expect(page.getByRole('main').getByRole('link', { name: 'Cordless drill' })).toBeVisible()

  await page.goto(above)
  const main = page.getByRole('main')
  await expect(main.getByRole('link', { name: 'Cordless drill' })).toBeVisible()
  await expect(main.getByRole('link', { name: t('collections.fromCollection', { name: 'Workshop equipment' }) })).toBeVisible()
  await expect(page.getByRole('button', { name: t('collections.removeEntry', { name: 'Bicycle pump' }) })).toBeVisible()
  await expect(page.getByRole('button', { name: t('collections.removeEntry', { name: 'Cordless drill' }) })).toHaveCount(0)
  await showCollection(page, 'collections')
  await expect(below).toContainText(t('collections.below.privateHint', { names: 'Workshop equipment' }))
  await expectFitsOnPhone(page)

  // Visitors only see it once the collection below is public itself.
  const visitor = await openAsVisitor(browser, link)
  await expect(visitor.getByText('Bicycle pump')).toBeVisible()
  await expect(visitor.getByText('Cordless drill')).toHaveCount(0)
  await page.goto(child)
  await publish(page)
  await visitor.reload()
  await expect(visitor.getByText('Cordless drill')).toBeVisible()

  await page.goto(above)
  await showCollection(page, 'collections')
  await below.getByRole('button', { name: t('collections.below.takeOut', { name: 'Workshop equipment' }) }).click()
  await expect(below.getByRole('link')).toHaveCount(0)
  await showCollection(page, 'entries')
  await expect(main.getByRole('link', { name: 'Bicycle pump' })).toBeVisible()
  await expect(main.getByRole('link', { name: 'Cordless drill' })).toHaveCount(0)
})

test('the edit form moves a collection', async ({ page }) => {
  await createCollection(page, 'Travel', [])
  await createCollection(page, 'Cycling', [])
  await button(page, 'collections.edit').click()
  const parent = page.locator('select[name=parent]')
  await expect(parent.getByRole('option', { name: 'Travel' })).toHaveCount(1)
  // Not below itself.
  await expect(parent.getByRole('option', { name: 'Cycling' })).toHaveCount(0)
  await parent.selectOption({ label: 'Travel' })
  await expectFitsOnPhone(page)
  await button(page, 'collections.save').click()
  await page.getByRole('navigation', { name: t('collections.partOf') }).getByRole('link', { name: 'Travel' }).click()
  await expect(page.getByRole('heading', { name: 'Travel', level: 1 })).toBeVisible()
  await showCollection(page, 'collections')
  await expect(page.getByTestId('collections-below').getByRole('link', { name: 'Cycling' })).toBeVisible()
})
