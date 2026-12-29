// Kits of nested collections, for members and for visitors.
import { expect, test } from '@playwright/test'
import { has, t } from '../support.ts'
import { createCollection, createKit, expectFitsOnPhone, openAsVisitor, publish, showCollection } from './helpers.ts'

test.skip(!has('modules/collections/CollectionsBelow.tsx') || !has('modules/collections/KitsSection.tsx'), 'no nested collections with kits')

test('a collection shows the kits of the ones below it', async ({ page, browser }) => {
  test.setTimeout(90_000)
  const { clamp } = await createKit(page, 'Nested kit')
  await createCollection(page, 'Kits below', [clamp])
  await showCollection(page, 'kits')
  await page.getByLabel(t('collections.kits.pick')).selectOption({ label: 'Nested kit' })
  await page.getByRole('button', { name: t('collections.kits.add'), exact: true }).click()
  await expect(page.getByRole('button', { name: t('collections.removeEntry', { name: 'Nested kit' }), exact: true })).toBeVisible()
  await publish(page)
  const below = page.url()

  await createCollection(page, 'Kits above', [])
  const above = page.url()
  const link = await publish(page)
  await page.goto(below)
  await page.getByRole('button', { name: t('collections.edit'), exact: true }).click()
  await page.locator('select[name=parent]').selectOption({ label: 'Kits above' })
  await page.getByRole('button', { name: t('collections.save'), exact: true }).click()
  await expect(page.getByRole('navigation', { name: t('collections.partOf') })).toBeVisible()

  await page.goto(above)
  await showCollection(page, 'kits')
  const kit = page.getByRole('listitem').filter({ hasText: 'Nested kit' })
  await expect(kit.getByRole('link', { name: t('collections.fromCollection', { name: 'Kits below' }) })).toBeVisible()
  await expect(kit.getByRole('button')).toHaveCount(0)
  await expectFitsOnPhone(page)

  const visitor = await openAsVisitor(browser, link)
  await expect(visitor.getByText('Nested kit').first()).toBeVisible()
  await expect(visitor.getByText(clamp).first()).toBeVisible()
  await visitor.context().close()

  // Other tests expect only their own kits.
  await page.goto('/app/loans/kits')
  page.on('dialog', (dialog) => void dialog.accept())
  const card = page.locator('main div').filter({ has: page.getByRole('heading', { name: 'Nested kit' }) }).filter({ has: page.getByRole('button', { name: t('actions.delete'), exact: true }) }).last()
  await card.getByRole('button', { name: t('actions.delete'), exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Nested kit' })).toHaveCount(0)
})
