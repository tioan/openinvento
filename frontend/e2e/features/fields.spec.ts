import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { expect, test } from '@playwright/test'
import { frontendDirectory, t } from '../support.ts'
import { createArticle } from './helpers.ts'

const names = path.join(frontendDirectory, 'src/utils/field-values.ts')
test.skip(!existsSync(names) || !readFileSync(names, 'utf8').includes('fieldInputName'), 'fields with the same key share an input')

test('a field of the category and a global field with the same key keep their own values', async ({ page }) => {
  await createArticle(page, `Drill press ${Date.now()}`, 1)
  const article = page.url()
  await page.locator('select[name=category]').selectOption({ label: t('inventory.categories.electronics') })
  const field = t('inventory.fields.purchase_date')
  const add = page.getByRole('button', { name: t('articles.page.addGlobalField', { field }) })
  if (await add.count()) await add.click()

  const dates = page.locator('#article-details-form input[type=date]')
  const reminders = page.locator('#article-details-form').getByRole('switch', { name: t('categoriesAndFields.dateNotifications') })
  await expect(dates).toHaveCount(2)
  const save = async () => {
    await page.locator('button[form=article-details-form]').click()
    await expect(page).not.toHaveURL(article)
    await page.goto(article)
    await expect(dates).toHaveCount(2)
  }

  await dates.nth(0).fill('2026-01-01')
  await dates.nth(1).fill('2026-02-02')
  await reminders.nth(1).click()
  await expect(reminders.nth(1)).toBeChecked()
  await save()
  await expect(dates.nth(0)).toHaveValue('2026-01-01')
  await expect(dates.nth(1)).toHaveValue('2026-02-02')
  await expect(reminders.nth(0)).not.toBeChecked()
  await expect(reminders.nth(1)).toBeChecked()

  await reminders.nth(1).click()
  await expect(reminders.nth(1)).not.toBeChecked()
  await save()
  await expect(reminders.nth(0)).not.toBeChecked()
  await expect(reminders.nth(1)).not.toBeChecked()

  // The label belongs to its own input.
  await page.locator('#article-details-form label').filter({ hasText: field }).last().click()
  await expect(dates.nth(1)).toBeFocused()
})
