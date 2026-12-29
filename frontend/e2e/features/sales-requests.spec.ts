import { expect, test, type Page } from '@playwright/test'
import { has, hasText, locale, t } from '../support.ts'
import { answerQuestions, button, createArticle, createKit, expectFitsOnPhone, expectNoSidewaysScrolling, look, offerKit, openAsVisitor, publicLinkField, salesSettings, takeScreenshot, visitorText } from './helpers.ts'

test.skip(!has('modules/sales/PurchaseRequests.tsx'), 'visitors cannot ask to buy something')

const money = (amount: number) => new Intl.NumberFormat(locale.slice(0, 2), { style: 'currency', currency: 'EUR' }).format(amount)

/** Put the article that is open up for sale. */
async function offerArticle(page: Page, price: string) {
  const card = page.locator('section[aria-labelledby^=sales-]')
  await card.getByRole('switch').click()
  await card.getByRole('spinbutton').first().fill(price)
  const currency = page.getByLabel(t('sales.currency'), { exact: false }).first()
  if (await currency.count()) await currency.selectOption('EUR')
  await button(page, 'sales.save').click()
  await expect(button(page, 'sales.save')).toBeDisabled()
}

/** Make the sales page public and take requests. Returns the link. */
async function takeRequests(page: Page) {
  await page.goto(salesSettings)
  const pageSwitch = page.getByRole('switch', { name: t('sales.public.enable') })
  await expect(pageSwitch).toBeVisible()
  if (!await pageSwitch.isChecked()) {
    await pageSwitch.click()
    await page.getByRole('dialog').getByRole('button', { name: t('sales.public.confirm'), exact: true }).click()
  }
  await expect(publicLinkField(page)).toBeVisible()
  const requestSwitch = page.getByRole('switch', { name: t('sales.requests.enable') })
  if (!await requestSwitch.isChecked()) await requestSwitch.click()
  await expect(page.getByLabel(t(visitorText('retention')))).toBeVisible()
  return publicLinkField(page).inputValue()
}

async function fillContact(visitor: Page, email: string) {
  await visitor.locator('input[name=name]').fill('Robin Example')
  await visitor.locator('input[name=email]').fill(email)
  await visitor.locator('textarea[name=message]').fill('I can come any evening')
}

test('a visitor asks for an article, and it is held and sold', async ({ page, browser }) => {
  test.setTimeout(60_000)
  const name = `Tripod ${Date.now()}`
  const email = `robin${Date.now()}@example.org`
  await createArticle(page, name, 3)
  await offerArticle(page, '20')
  const link = await takeRequests(page)
  await expectFitsOnPhone(page)

  const visitor = await openAsVisitor(browser, link)
  await visitor.getByRole('button', { name: t('sales.requests.interestedIn', { name }), exact: true }).click()
  const form = visitor.getByRole('dialog')
  await form.getByRole('spinbutton').first().fill('2')
  await form.getByRole('spinbutton').last().fill('15')
  await expect(form).toContainText(t('sales.requests.total', { total: money(30) }))
  await fillContact(visitor, email)
  await expectNoSidewaysScrolling(visitor)
  await takeScreenshot(visitor)
  await form.locator('button[type=submit]').click()
  await expect(form.getByRole('textbox', { name: t(visitorText('link')) })).toHaveValue(/\/public\/sales\/requests\//)
  await form.getByRole('switch').click()
  await button(visitor, visitorText('done')).click()
  const remembered = visitor.getByRole('link', { name: `${name} × 2` })
  await expect(remembered).toBeVisible()
  await expectNoSidewaysScrolling(visitor)

  await page.goto('/app/sales')
  const requests = page.locator('section[aria-labelledby=sales-requests]')
  const request = requests.getByRole('listitem').filter({ hasText: email })
  await expect(request).toContainText('I can come any evening')
  await expect(request).toContainText(t('sales.requests.available'))
  await expectFitsOnPhone(page)
  await request.getByRole('button', { name: t(visitorText('accept')), exact: true }).click()
  const dialog = page.getByRole('dialog')
  await dialog.locator('textarea').fill('Ring at number 7')
  await dialog.getByRole('button', { name: t(visitorText('accept')), exact: true }).click()
  await expect(request).toContainText(t('sales.requests.state.held'))

  // Members see that it is held, but not for whom.
  const offer = page.locator('section[aria-labelledby=sales-offers] > ul > li').filter({ hasText: name })
  await expect(offer).toContainText(t('sales.requestedHold'))
  await expect(offer).not.toContainText('Robin')
  await expect(offer.getByRole('button', { name: t('sales.holdSold'), exact: true })).toHaveCount(0)

  await remembered.click()
  await expect(visitor.getByRole('heading', { name: t('sales.requests.state.held') })).toBeVisible()
  await expect(visitor.getByText('Ring at number 7')).toBeVisible()
  await expectNoSidewaysScrolling(visitor)
  await takeScreenshot(visitor)

  // The price they agreed on is filled in.
  await request.getByRole('button', { name: t('sales.sellTitle', { name }), exact: true }).click()
  await expect(dialog.getByRole('spinbutton').first()).toHaveValue('2')
  await expect(dialog.getByRole('spinbutton').last()).toHaveValue('15.00')
  await dialog.locator('button[type=submit]').click()
  await expect(request).toContainText(t('sales.requests.state.sold'))
  await expectFitsOnPhone(page)
  await visitor.reload()
  await expect(visitor.getByRole('heading', { name: t('sales.requests.state.sold') })).toBeVisible()

  const asked = await answerQuestions(page)
  await request.getByRole('button', { name: t(visitorText('remove')), exact: true }).click()
  await look(page, 'question-delete-request')
  await expect(request).toHaveCount(0)
  if (hasText('visitorRequests.removeQuestion.title')) expect(asked[0]).toContain(t('visitorRequests.removeQuestion.title'))
})

test('several things in one request, and what is sold out is declined', async ({ page, browser }) => {
  test.setTimeout(60_000)
  const name = `Loom ${Date.now()}`
  const [first, second] = [`kim${Date.now()}@example.org`, `alex${Date.now()}@example.org`]
  await createKit(page, name)
  await offerKit(page, name)
  const single = `Rug ${name}`
  await createArticle(page, single, 1)
  await offerArticle(page, '8')
  const link = await takeRequests(page)

  const visitor = await openAsVisitor(browser, link)
  await visitor.getByRole('button', { name: t('sales.requests.interestedIn', { name }), exact: true }).click()
  await button(visitor, 'sales.requests.chooseMore').click()
  await expect(visitor.getByText(t('sales.requests.chosen_one', { count: 1 }), { exact: true })).toBeVisible()
  await visitor.getByRole('button', { name: t('sales.requests.addNamed', { name: single }), exact: true }).click()
  await button(visitor, 'sales.requests.continue').click()
  await fillContact(visitor, first)
  await expectNoSidewaysScrolling(visitor)
  await takeScreenshot(visitor)
  await visitor.getByRole('dialog').locator('button[type=submit]').click()
  const requestLink = await visitor.getByRole('textbox', { name: t(visitorText('link')) }).inputValue()
  await button(visitor, visitorText('done')).click()

  await visitor.getByRole('button', { name: t('sales.requests.interestedIn', { name: single }), exact: true }).click()
  await fillContact(visitor, second)
  await visitor.getByRole('dialog').locator('button[type=submit]').click()
  await button(visitor, visitorText('done')).click()

  // The rug goes to someone else who came by.
  await page.goto('/app/sales')
  await page.getByRole('button', { name: t('sales.sellTitle', { name: single }), exact: true }).click()
  await page.getByRole('dialog').locator('button[type=submit]').click()
  const requests = page.locator('section[aria-labelledby=sales-requests]')
  await expect(requests).toContainText(t('sales.requests.soldOut', { name: single }))
  await expectFitsOnPhone(page)
  const declined = await answerQuestions(page)
  await requests.locator('div').filter({ hasText: t('sales.requests.soldOut', { name: single }) }).getByRole('button').click()
  await look(page, 'question-decline-rest')
  await expect(requests).not.toContainText(t('sales.requests.soldOut', { name: single }))
  if (hasText('sales.requests.declineRestQuestion.title')) expect(declined[0]).toContain(t('sales.requests.declineRestQuestion.text', { name: single }))
  await expect(requests.getByRole('listitem').filter({ hasText: second })).toContainText(t('sales.requests.state.declined'))

  const request = requests.getByRole('listitem').filter({ hasText: first })
  await request.getByRole('button', { name: t(visitorText('accept')), exact: true }).click()
  await page.getByRole('dialog').getByRole('button', { name: t(visitorText('accept')), exact: true }).click()
  await expect(request).toContainText(t('sales.requests.state.partly'))
  await visitor.goto(requestLink)
  await expect(visitor.getByRole('heading', { name: t('sales.requests.state.partly') })).toBeVisible()
  await expectNoSidewaysScrolling(visitor)
  await takeScreenshot(visitor)

  const released = await answerQuestions(page)
  await request.getByRole('button', { name: `${t('sales.requests.release')}: ${name}` }).click()
  await look(page, 'question-release-reservation')
  await expect(request).toContainText(t('sales.requests.state.released'))
  if (hasText('sales.requests.releaseQuestion.title')) expect(released[0]).toContain(t('sales.requests.releaseQuestion.text', { name }))
})

test('a visitor withdraws a request', async ({ page, browser }) => {
  const name = `Basket ${Date.now()}`
  await createArticle(page, name, 1)
  await offerArticle(page, '5')
  const visitor = await openAsVisitor(browser, await takeRequests(page))
  await visitor.getByRole('button', { name: t('sales.requests.interestedIn', { name }), exact: true }).click()
  await fillContact(visitor, 'sam@example.org')
  await visitor.getByRole('dialog').locator('button[type=submit]').click()
  await visitor.goto(await visitor.getByRole('textbox', { name: t(visitorText('link')) }).inputValue())
  await answerQuestions(visitor)
  await button(visitor, visitorText('withdraw')).click()
  await expect(visitor.getByRole('heading', { name: t(visitorText('page.withdrawn')) })).toBeVisible()
  await expectNoSidewaysScrolling(visitor)
})
