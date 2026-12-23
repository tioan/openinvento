import { expect, test, type Browser, type Page } from '@playwright/test'
import { day, has, locale, t } from '../support.ts'
import { button, createArticle, expectFitsOnPhone, expectNoSidewaysScrolling, picture, takeScreenshot } from './helpers.ts'
import { card, field, line, money, openPurchases, pick, total } from './purchases.ts'

test.skip(!has('modules/purchases/PurchasesCard.tsx'), 'no purchases module')
test.describe.configure({ mode: 'serial' })

test('record a receipt with a new article, more of one and one that is already counted', async ({ page }) => {
  const id = Date.now()
  const [clamp, saw, bench] = [`Clamp ${id}`, `Saw ${id}`, `Bench ${id}`]
  await createArticle(page, saw, 2)
  await createArticle(page, bench, 1)
  await openPurchases(page)

  await button(page, 'purchases.record').click()
  const dialog = page.getByRole('dialog')
  await field(dialog, 'purchases.fields.shop').fill(`Example Tools ${id}`)
  await field(dialog, 'purchases.fields.orderNumber').fill('A-1001')

  await field(line(dialog, 1), 'purchases.line.name').fill(clamp)
  await pick(page, line(dialog, 1), 'purchases.line.place', 'Garage')
  await field(line(dialog, 1), 'purchases.line.quantity').fill('3')
  await field(line(dialog, 1), 'purchases.line.priceFor').selectOption('piece')
  await line(dialog, 1).getByRole('spinbutton').last().fill('5')
  await expect(line(dialog, 1)).toContainText(t('purchases.line.makesAll', { price: money(15) }))

  await dialog.getByRole('button', { name: t('purchases.line.add'), exact: true }).click()
  await field(line(dialog, 2), 'purchases.line.kind').selectOption('stock')
  await pick(page, line(dialog, 2), 'purchases.line.article', saw)
  await field(line(dialog, 2), 'purchases.line.quantity').fill('2')
  await line(dialog, 2).getByRole('spinbutton').last().fill('20')

  // Forgetting the article says which line it is.
  await dialog.getByRole('button', { name: t('purchases.line.add'), exact: true }).click()
  await field(line(dialog, 3), 'purchases.line.kind').selectOption('document')
  await line(dialog, 3).getByRole('spinbutton').last().fill('65')
  await field(dialog, 'purchases.fields.postage', { currency: 'EUR' }).fill('5')
  await dialog.locator('button[type=submit]').click()
  await expect(dialog.getByRole('alert')).toHaveText(t('purchases.errors.lineIncomplete', { line: 3 }))
  await pick(page, line(dialog, 3), 'purchases.line.article', bench)

  await dialog.getByRole('button', { name: t('purchases.fields.addDiscount'), exact: true }).click()
  await field(dialog, 'purchases.fields.discount', { currency: 'EUR' }).fill('10')
  await expect(dialog).toContainText(total(95))
  await dialog.locator('input[type=file]').setInputFiles(await picture(page, 'receipt of someone.jpg', 'white', 300, 400))
  await field(dialog, 'purchases.receipts.link').fill('https://shop.example/orders/1001')
  await expectFitsOnPhone(page)
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)

  // The purchase opens. 100 for the articles, 5 less for all of them together.
  const main = page.getByRole('main')
  await expect(main.getByRole('heading', { name: `Example Tools ${id}` })).toBeVisible()
  await expect(main).toContainText(total(95))
  await expect(main.getByRole('listitem').filter({ hasText: clamp })).toContainText(t('purchases.line.eachWithShare_other', { price: money(4.75) }))
  await expect(main.getByRole('listitem').filter({ hasText: saw })).toContainText(t('purchases.line.eachWithShare_other', { price: money(9.5) }))
  await expect(main.getByRole('link', { name: 'https://shop.example/orders/1001' })).toHaveAttribute('rel', /noopener/)
  await expect(main).not.toContainText('receipt of someone')
  await expectFitsOnPhone(page)
  const downloading = page.waitForEvent('download')
  await button(page, 'purchases.receipts.download', { name: t('purchases.receipts.number', { number: 1 }) }).click()
  expect((await downloading).suggestedFilename()).not.toContain('someone')

  // Only the second one adds to what was there.
  await main.getByRole('link', { name: saw }).click()
  await expect(page.locator('input[name=quantity]')).toHaveValue('4')
  await expect(card(page)).toContainText(`Example Tools ${id}`)
  await expectFitsOnPhone(page)
  await page.goBack()
  await main.getByRole('link', { name: bench }).click()
  await expect(page.locator('input[name=quantity]')).toHaveValue('1')
  await page.goBack()
  await main.getByRole('link', { name: clamp }).click()
  await expect(page.locator('input[name=quantity]')).toHaveValue('3')

  // The list finds it by an article and by the order number.
  await page.goto('/app/purchases')
  const search = page.getByRole('searchbox', { name: t('purchases.search') })
  const row = main.getByRole('button').filter({ hasText: `Example Tools ${id}` })
  await search.fill(clamp)
  await expect(row).toHaveCount(1)
  await search.fill('nothing is called that')
  await expect(row).toHaveCount(0)
  await expect(main).toContainText(t('purchases.nothingFound'))
  await search.fill('a-1001')
  await expect(row.first()).toBeVisible()
  await expectFitsOnPhone(page)
})

test('record from the page of an article, which then knows the new quantity', async ({ page }) => {
  const name = `Drill ${Date.now()}`
  await openPurchases(page)
  await createArticle(page, name, 1)
  await expect(card(page)).toContainText(t('purchases.card.none'))
  await card(page).getByRole('button', { name: t('purchases.record') }).click()
  const dialog = page.getByRole('dialog')
  await expect(field(dialog, 'purchases.line.article')).toHaveValue(new RegExp(name))
  await field(dialog, 'purchases.fields.shop').fill('Corner Shop')
  await field(dialog, 'purchases.fields.date').fill(day(-3))
  await field(dialog, 'purchases.line.kind').selectOption('stock')
  await field(dialog, 'purchases.line.quantity').fill('4')
  await line(dialog, 1).getByRole('spinbutton').last().fill('10')
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  await expect(card(page)).toContainText(t('purchases.card.pieces_other', { count: 4, price: money(2.5) }))

  // Saving the open form doesn't take the new pieces away again.
  await expect(page.locator('input[name=quantity]')).toHaveValue('5')
  await page.locator('input[name=name]').fill(`${name} blue`)
  await page.locator('button[form=article-details-form]').click()
  await expect(page).toHaveURL(/\/app\/areas\/[0-9a-f-]+$/)
  await page.getByRole('heading', { name: `${name} blue`, exact: true }).click()
  await expect(page.locator('input[name=quantity]')).toHaveValue('5')
})

test('correct a purchase, change its articles and receipts, then undo it', async ({ page }) => {
  const id = Date.now()
  const [rope, hook] = [`Rope ${id}`, `Hook ${id}`]
  await openPurchases(page)
  await button(page, 'purchases.record').click()
  const dialog = page.getByRole('dialog')
  const main = page.getByRole('main')
  await field(dialog, 'purchases.fields.shop').fill(`Boat Shop ${id}`)
  await field(dialog, 'purchases.fields.date').fill('')
  await field(line(dialog, 1), 'purchases.line.name').fill(rope)
  await field(line(dialog, 1), 'purchases.line.quantity').fill('5')
  await field(line(dialog, 1), 'purchases.line.priceUnknown').check()
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  await expect(main).toContainText(t('purchases.totalUnknown'))
  await expect(main).toContainText(t('purchases.noDate'))

  await button(page, 'purchases.edit').click()
  await main.locator('fieldset input[type=number]').first().fill('12.5')
  await main.getByLabel(t('purchases.fields.date'), { exact: false }).fill(day(-1))
  await expectFitsOnPhone(page)
  await button(page, 'purchases.save').click()
  await expect(main).toContainText(total(12.5))
  await expect(main).toContainText(t('purchases.line.each', { price: money(2.5) }))

  await button(page, 'purchases.line.add').click()
  await field(dialog, 'purchases.line.name').fill(hook)
  await dialog.getByRole('spinbutton').last().fill('3')
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  await expect(main).toContainText(total(15.5))
  await main.getByRole('button', { name: t('purchases.line.removeName', { name: hook }) }).click()
  await dialog.getByRole('radio').last().check()
  await dialog.getByRole('button', { name: t('purchases.line.remove'), exact: true }).click()
  await expect(dialog).toHaveCount(0)
  await expect(main).toContainText(total(12.5))

  await main.locator('input[type=file]').setInputFiles(await picture(page, 'a.jpg', 'white', 200, 200))
  await button(page, 'purchases.receipts.add').click()
  const receipts = page.locator('section[aria-labelledby=purchase-receipts]')
  await expect(receipts.getByRole('listitem')).toHaveCount(1)
  page.once('dialog', (question) => void question.accept())
  await receipts.getByRole('listitem').getByRole('button').last().click()
  await expect(receipts).toContainText(t('purchases.receipts.none'))
  // Something that isn't a receipt is refused, and the purchase stays.
  await main.locator('input[type=file]').setInputFiles({ name: 'a.pdf', mimeType: 'application/pdf', buffer: Buffer.from('no document') })
  await button(page, 'purchases.receipts.add').click()
  await expect(receipts.getByRole('alert')).toBeVisible()

  await button(page, 'purchases.undo').click()
  await dialog.getByRole('radio').last().check()
  await expect(dialog).toContainText(t('purchases.remove.withPieces_other', { count: 5 }))
  await expectFitsOnPhone(page)
  await dialog.getByRole('button', { name: t('purchases.undo'), exact: true }).click()
  await expect(main.getByRole('status')).toContainText(t('purchases.undone'))
  await main.getByRole('status').getByRole('link', { name: rope }).click()
  await expect(page.locator('input[name=quantity]')).toHaveValue('0')
  await expect(card(page)).toContainText(t('purchases.card.none'))
})

/** Another member of the same inventory, in an own window. */
async function openAsMember(browser: Browser, page: Page, name: string) {
  const token = (await page.context().cookies()).find((cookie) => cookie.name === 'csrftoken')?.value ?? ''
  const headers = { 'X-CSRFToken': token, Referer: page.url() }
  const password = 'a-password-only-for-the-ui-tests'
  const created = await page.request.post('/api/users/', { headers, data: { username: name, name, email: `${name}@example.org`, password } })
  expect(created.status(), await created.text()).toBe(201)
  const [inventory] = await (await page.request.get('/api/inventories/')).json()
  const added = await page.request.post(`/api/inventories/${inventory.uuid}/members/`, { headers, data: { user_uuid: (await created.json()).uuid } })
  expect(added.status()).toBe(201)

  const context = await browser.newContext({ storageState: { cookies: [], origins: [] }, viewport: { width: 390, height: 844 }, locale })
  const member = await context.newPage()
  await member.goto('/')
  await member.locator('#identifier').fill(name)
  await member.locator('#password').fill(password)
  await member.locator('button[type=submit]').click()
  await expect(member).toHaveURL(/\/app\/dashboard$|\/auth\/reset$/)
  if (member.url().endsWith('/auth/reset')) {
    await member.locator('#new-password').fill(`${password}-2`)
    await member.locator('#confirm-password').fill(`${password}-2`)
    await member.locator('button[type=submit]').click()
    await expect(member).toHaveURL(/\/app\/dashboard$/)
  }
  return member
}

test('other members see nothing until the owner allows it', async ({ browser, page }) => {
  const name = `member-${Date.now()}`
  const article = `Anvil ${Date.now()}`
  await openPurchases(page)
  await createArticle(page, article, 1)
  const articleURL = page.url()
  const member = await openAsMember(browser, page, name)

  await member.goto(articleURL)
  await expect(member.locator('input[name=quantity]')).toHaveValue('1')
  await expect(card(member)).toHaveCount(0)
  await member.goto('/app/purchases')
  await expect(member.getByRole('main')).toContainText(t('purchases.noAccess'))
  await expectNoSidewaysScrolling(member)
  await takeScreenshot(member)

  await page.goto('/app/inventory-settings/purchases')
  const level = page.getByLabel(name, { exact: false }).first()
  await level.selectOption('see')
  await expect(level).toBeEnabled()
  await expect(level).toHaveValue('see')
  await expectFitsOnPhone(page)

  // Seeing isn't recording.
  await member.reload()
  await expect(member.getByRole('searchbox').or(member.getByText(t('purchases.none'))).first()).toBeVisible()
  await expect(button(member, 'purchases.record')).toHaveCount(0)
  await member.goto(articleURL)
  await expect(card(member)).toBeVisible()
  await expect(card(member).getByRole('button')).toHaveCount(0)
  await level.selectOption('record')
  await expect(level).toBeEnabled()
  await member.reload()
  await expect(card(member).getByRole('button', { name: t('purchases.record') })).toBeVisible()
  await member.goto('/app/inventory-settings/purchases')
  await expect(member.getByRole('main')).toContainText(t('purchases.settings.own.record'))
  await expect(member.getByRole('main').locator('select')).toHaveCount(0)
  await level.selectOption('none')
  await expect(level).toBeEnabled()
  await member.context().close()
})
