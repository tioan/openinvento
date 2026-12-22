import { expect, test } from '@playwright/test'
import { day, has, t } from '../support.ts'
import { button, createCollection, expectFitsOnPhone, expectNoSidewaysScrolling, look, openAsVisitor, pickEntry, publish } from './helpers.ts'

test.skip(!has('modules/collections/KitsSection.tsx'), 'no kits in collections')

test('a visitor asks for a kit together with an entry', async ({ page, browser }) => {
  await page.goto('/app/loans/kits')
  await button(page, 'loans.kits.new').click()
  await page.locator('main form input').first().fill('Visitor kit')
  await pickEntry(page, 'Bicycle pump')
  await page.locator('main form button[type=submit]').click()
  await expect(page.getByRole('heading', { name: 'Visitor kit' })).toBeVisible()

  await createCollection(page, 'Kit shelf', ['Stapler'])
  const link = await publish(page)
  await page.locator('[id^=collection-requests-]').first().click()
  await expect(page.locator('[id^=collection-requests-][id$=-members]')).toBeVisible()
  await page.getByRole('combobox', { name: t('collections.kits.pick') }).selectOption({ label: 'Visitor kit' })
  await page.getByRole('button', { name: t('collections.kits.add') }).click()
  const kit = page.getByRole('listitem').filter({ hasText: 'Visitor kit' })
  await expect(kit).toContainText('Bicycle pump')
  await expect(page.getByText(t('collections.kits.publicHint'))).toBeVisible()
  await expectFitsOnPhone(page)
  await look(page, 'kits-collection')

  const visitor = await openAsVisitor(browser, link)
  const card = visitor.getByRole('listitem').filter({ hasText: 'Visitor kit' })
  await expect(card).toContainText(t('collections.kits.contents', { items: 'Bicycle pump' }))
  await expectNoSidewaysScrolling(visitor)
  await look(visitor, 'kits-public')
  await card.getByRole('button').click()
  const form = visitor.getByRole('dialog')
  await form.getByRole('button', { name: t('collections.requests.chooseMore') }).click()
  await visitor.getByRole('button', { name: t('collections.requests.addNamed', { name: 'Stapler' }) }).click()
  await button(visitor, 'collections.requests.continue').click()
  await form.locator('input[type=date]').first().fill(day(3))
  await form.locator('input[type=date]').last().fill(day(5))
  await form.locator('input[name=name]').fill('Kim Example')
  await form.locator('input[name=email]').fill('kim@example.org')
  await look(visitor, 'kits-form')
  await form.locator('button[type=submit]').click()
  await expect(button(visitor, 'collections.requests.done')).toBeVisible()

  await page.reload()
  const request = page.getByRole('listitem').filter({ hasText: 'kim@example.org' })
  await expect(request.getByText(t('collections.requests.free'))).toHaveCount(2)
  await request.getByRole('button', { name: t('collections.requests.accept'), exact: true }).click()
  await page.getByRole('dialog').getByRole('button', { name: t('collections.requests.accept'), exact: true }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(request).toContainText(t('collections.requests.state.accepted'))

  // The kit is one reservation with its contents. Leave everything free for the other tests.
  await page.goto('/app/loans')
  for (const name of ['Visitor kit', 'Stapler']) {
    const row = page.locator('div.border-b').filter({ hasText: name, has: button(page, 'loans.reservations.cancel') })
    if (name === 'Visitor kit') await expect(row).toContainText('Bicycle pump')
    await row.getByRole('button', { name: t('loans.reservations.cancel'), exact: true }).click()
    await expect(row).toHaveCount(0)
  }
  await page.goto('/app/loans/kits')
  page.on('dialog', (dialog) => void dialog.accept())
  const kitCard = page.locator('main div').filter({ has: page.getByRole('heading', { name: 'Visitor kit' }) }).filter({ has: button(page, 'actions.delete') }).last()
  await kitCard.getByRole('button', { name: t('actions.delete'), exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Visitor kit' })).toHaveCount(0)
})
