import { expect, test } from '@playwright/test'
import { has } from '../support.ts'
import { Fixtures, call, selectedInventory } from './api.ts'

// The fix came together with this file.
test.skip(!has('../backend/openinvento/changed_fields.py'), 'saving writes back everything')

test('saving another name keeps what was taken from the stock meanwhile', async ({ page }) => {
  await page.goto('/app/dashboard')
  const things = new Fixtures(page, (await selectedInventory(page)).uuid)
  const area = await things.entry('Paint cupboard', { type: 'area' })
  const paint = await things.entry('Blue paint', { parent: area, quantity: 10, description: 'Matt' })
  const stored = () => call(page, 'GET', `/api/entries/${paint}/`)
  const save = async (name: string, value: string) => {
    await page.goto(`/app/articles/${paint}`)
    await expect(page.locator('input[name=quantity]')).not.toHaveValue('')
    // Somebody else takes three while the page is open.
    await call(page, 'POST', `/api/entries/${paint}/stock/`, { change: -3 })
    await page.locator(`input[name=${name}]`).fill(value)
    await page.locator('button[form=article-details-form]').click()
    await expect(page).toHaveURL(new RegExp(`/app/areas/${area}$`))
  }

  await save('name', 'Navy paint')
  expect(await stored()).toMatchObject({ name: 'Navy paint', quantity: 7, description: 'Matt', parent: area })

  // A typed quantity is what somebody has counted, so it wins.
  await save('quantity', '20')
  expect(await stored()).toMatchObject({ name: 'Navy paint', quantity: 20 })
  await things.remove()
})
