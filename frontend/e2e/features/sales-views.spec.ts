import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { answerQuestions, button, createArticle, expectFitsOnPhone, expectNoSidewaysScrolling, listText, look, openAsVisitor, picture, publicLinkField, salesSettings, takeScreenshot } from './helpers.ts'

test.skip(!has('modules/sales/ViewCount.tsx'), 'views of the sales page are not counted')

const pageSwitch = (page: Page) => page.getByRole('switch', { name: t('sales.public.enable') })
const countSwitch = (page: Page) => page.getByRole('switch', { name: t('sales.views.enable') })
const numbers = (views: number, visitors: number, period = 'month') => t(`sales.views.${period}`, {
  views: t(`sales.views.views_${views === 1 ? 'one' : 'other'}`, { count: views }),
  visitors: t(`sales.views.visitors_${visitors === 1 ? 'one' : 'other'}`, { count: visitors }),
})
const counted = (page: Page) => page.waitForResponse((response) => response.url().endsWith('/views/') && response.request().method() === 'POST')

test.afterEach(async ({ page }) => {
  await page.goto(salesSettings)
  await expect(pageSwitch(page)).toBeVisible()
  if (await countSwitch(page).isChecked()) {
    await countSwitch(page).click()
    await expect(countSwitch(page)).not.toBeChecked()
  }
  if (await pageSwitch(page).isChecked()) await pageSwitch(page).click()
  await expect(publicLinkField(page)).toHaveCount(0)
})

test('members see how often the page and an offer were looked at', async ({ page, browser }) => {
  test.setTimeout(60_000)
  const name = `Lantern ${Date.now()}`
  await createArticle(page, name, 1)
  const article = page.url()
  await page.locator('form input[type=file]').first().setInputFiles(await picture(page, 'main.jpg', 'black'))
  await page.locator('button[form=article-details-form]').click()
  await expect(page).not.toHaveURL(article)
  await page.goto(article)
  const card = page.locator('section[aria-labelledby^=sales-]')
  await card.getByRole('switch').click()
  await card.locator('select').first().selectOption('free')
  await button(page, 'sales.save').click()
  await expect(button(page, 'sales.save')).toBeDisabled()

  await page.goto(salesSettings)
  await expect(pageSwitch(page)).toBeVisible()
  // The tests of the requests leave it public.
  if (!await pageSwitch(page).isChecked()) {
    await pageSwitch(page).click()
    await page.getByRole('dialog').getByRole('button', { name: t('sales.public.confirm'), exact: true }).click()
  }
  await expect(publicLinkField(page)).toBeVisible()
  const link = await publicLinkField(page).inputValue()

  // Nothing is reported while it is off.
  const visitor = await openAsVisitor(browser, link)
  const notice = visitor.getByText(t('sales.views.notice'), { exact: true })
  await expect(visitor.getByRole('heading', { name })).toBeVisible()
  await expect(notice).toHaveCount(0)

  await countSwitch(page).click()
  await expect(countSwitch(page)).toBeChecked()
  const section = page.locator('section[aria-labelledby=sales-public]')
  await expect(section.getByText(numbers(0, 0), { exact: true })).toBeVisible()
  await Promise.all([counted(visitor), visitor.reload()])
  await expect(notice).toBeVisible()
  await Promise.all([counted(visitor), visitor.reload()])
  await Promise.all([counted(visitor), button(visitor, listText('openPhotos_one'), { name, count: 1 }).click()])
  await visitor.keyboard.press('Escape')
  await notice.scrollIntoViewIfNeeded()
  await expectNoSidewaysScrolling(visitor)
  await takeScreenshot(visitor)
  // A signed-in member doesn't count.
  await Promise.all([counted(page), page.goto(link)])

  await page.goto(salesSettings)
  await expect(section.getByText(numbers(2, 1), { exact: true })).toBeVisible()
  await expect(section.getByText(numbers(2, 1, 'year'), { exact: true })).toBeVisible()
  await page.goto('/app/sales')
  const offer = page.getByRole('listitem').filter({ hasText: name })
  await expect(offer.getByText(numbers(1, 1), { exact: true })).toBeVisible()
  const sort = page.getByRole('combobox', { name: t('sales.views.sort') })
  if (await sort.count()) {
    await sort.selectOption('views')
    await expect(page.locator('section[aria-labelledby=sales-offers]').getByRole('listitem').first()).toContainText(name)
  }
  await expectNoSidewaysScrolling(page)
  await page.goto(salesSettings)
  await section.getByText(numbers(2, 1), { exact: true }).scrollIntoViewIfNeeded()
  await expectNoSidewaysScrolling(page)
  await takeScreenshot(page)
  await expectFitsOnPhone(page)

  await answerQuestions(page)
  await button(page, 'sales.views.delete').click()
  await look(page, 'question-delete-numbers')
  await expect(section.getByText(numbers(0, 0), { exact: true })).toBeVisible()
  await expect(button(page, 'sales.views.delete')).toHaveCount(0)
})
