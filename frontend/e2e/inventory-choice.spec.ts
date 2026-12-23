import { expect, test } from '@playwright/test'

test('an inventory created in one tab stays chosen while an older tab is open', async ({ page, context }) => {
  const name = `Allotment ${Date.now()}`
  const older = await context.newPage()
  await older.goto('/app/dashboard')
  await page.goto('/app/dashboard')
  const switcher = (tab: typeof page) => tab.locator('[data-sidebar=header] button').first()
  await expect(switcher(older)).toContainText('(')
  const before = await page.evaluate(() => localStorage.getItem('selectedInventoryUuid'))

  await switcher(page).click()
  await page.getByRole('menuitem').nth(-2).click()
  const dialog = page.getByRole('dialog')
  await dialog.locator('input').fill(name)
  await dialog.locator('button[type=submit]').click()

  // The older tab loads the new inventory instead of going back to the one it knows.
  await expect(switcher(older)).toContainText(name)
  await expect(switcher(page)).toContainText(name)
  await page.reload()
  await expect(switcher(page)).toContainText(name)

  // Leave everything as it was for the other tests.
  const created = await page.evaluate(() => localStorage.getItem('selectedInventoryUuid'))
  expect(created).not.toBe(before)
  const token = (await context.cookies()).find((cookie) => cookie.name === 'csrftoken')?.value ?? ''
  const deleted = await page.request.delete(`/api/inventories/${created}/`, { headers: { 'X-CSRFToken': token, Referer: page.url() } })
  expect(deleted.ok(), await deleted.text()).toBe(true)
  // An inventory that is gone isn't chosen any more.
  await page.reload()
  await expect(switcher(page)).not.toContainText(name)
  await expect(switcher(older)).not.toContainText(name)
})
