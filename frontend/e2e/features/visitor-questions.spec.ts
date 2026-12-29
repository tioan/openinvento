import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { allowRequests, button, createArticle, createCollection, expectNoSidewaysScrolling, look, openAsVisitor, publicLinkField, publish, salesSettings } from './helpers.ts'

test.skip(!has('src/components/visitor-requests/discard.ts'), 'the visitor pages ask with the browser, and "Discard" does not ask')

/** The confirm dialog of the app. The form below it is hidden from roles while it is open. */
const question = (visitor: Page) => visitor.getByRole('alertdialog')
const cancelButton = (visitor: Page) => question(visitor).getByRole('button', { name: t('actions.cancel'), exact: true })

/** Answer the question that is open. It fades out, and its buttons count for the page until it is gone. */
async function answer(visitor: Page, button: ReturnType<Page['getByRole']>) {
  await button.click()
  await expect(question(visitor)).toHaveCount(0)
}
const keep = (visitor: Page) => answer(visitor, cancelButton(visitor))
const goAhead = (visitor: Page, key: string) => answer(visitor, question(visitor).getByRole('button', { name: t(key), exact: true }))

async function expectDiscardQuestion(visitor: Page) {
  await expect(question(visitor).getByRole('heading', { name: t('visitorRequests.discardQuestion.title'), exact: true })).toBeVisible()
  await expect(question(visitor)).toContainText(t('visitorRequests.discardQuestion.text'))
  await expect(cancelButton(visitor)).toBeFocused()
}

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
  await expect(page.getByLabel(t('visitorRequests.retention'))).toBeVisible()
  return publicLinkField(page).inputValue()
}

test('the sales page asks before a request with several items or typed details is thrown away', async ({ page, browser }) => {
  test.setTimeout(60_000)
  const [first, second] = [`Anvil ${Date.now()}`, `Bellows ${Date.now()}`]
  for (const name of [first, second]) {
    await createArticle(page, name, 1)
    await offerArticle(page, '5')
  }
  const visitor = await openAsVisitor(browser, await takeRequests(page))
  const form = visitor.getByRole('dialog')
  const interested = visitor.getByRole('button', { name: t('sales.requests.interestedIn', { name: first }), exact: true })
  const cancel = form.getByRole('button', { name: t('sales.cancel'), exact: true })
  const bar = visitor.getByRole('status').filter({ hasText: t('sales.requests.chosen_other', { count: 2 }) })

  // One item and nothing typed: nothing is lost, so nothing is asked.
  await interested.click()
  await cancel.click()
  await expect(form).toHaveCount(0)
  await expect(question(visitor)).toHaveCount(0)

  // Something typed: "Cancel" asks, and the form stays as it is unless the visitor goes ahead.
  await interested.click()
  await form.locator('input[name=name]').fill('Robin Example')
  await cancel.click()
  await expectDiscardQuestion(visitor)
  await expectNoSidewaysScrolling(visitor)
  await look(visitor, 'visitor-discard-form')
  await visitor.keyboard.press('Escape')
  await expect(question(visitor)).toHaveCount(0)
  await expect(form.locator('input[name=name]')).toHaveValue('Robin Example')
  // Escape in the form itself is "Cancel".
  await visitor.keyboard.press('Escape')
  await expectDiscardQuestion(visitor)
  await keep(visitor)
  await expect(form.locator('input[name=name]')).toHaveValue('Robin Example')
  await cancel.click()
  await goAhead(visitor, 'visitorRequests.discard')
  await expect(form).toHaveCount(0)
  await expect(question(visitor)).toHaveCount(0)

  // "Discard" in the bar follows the same rule: one item goes without a question, two don't.
  await interested.click()
  await button(visitor, 'sales.requests.chooseMore').click()
  await expect(visitor.getByText(t('sales.requests.chosen_one', { count: 1 }), { exact: true })).toBeVisible()
  await button(visitor, 'visitorRequests.discard').click()
  await expect(button(visitor, 'sales.requests.continue')).toHaveCount(0)
  await expect(question(visitor)).toHaveCount(0)

  await interested.click()
  await button(visitor, 'sales.requests.chooseMore').click()
  await visitor.getByRole('button', { name: t('sales.requests.addNamed', { name: second }), exact: true }).click()
  await expect(bar).toBeVisible()
  await button(visitor, 'visitorRequests.discard').click()
  await expectDiscardQuestion(visitor)
  await look(visitor, 'visitor-discard-bar')
  await keep(visitor)
  await expect(bar).toBeVisible()
  await button(visitor, 'visitorRequests.discard').click()
  await goAhead(visitor, 'visitorRequests.discard')
  await expect(button(visitor, 'sales.requests.continue')).toHaveCount(0)
  // Nothing of the old request is left: the next one starts with one item and empty fields.
  await interested.click()
  await expect(form.locator('input[name=name]')).toHaveValue('')
  await expect(form.getByRole('listitem')).toHaveCount(0)
})

test('a visitor is asked before requests leave the list of this browser, and before one is withdrawn', async ({ page, browser }) => {
  test.setTimeout(60_000)
  const name = `Chisel ${Date.now()}`
  await createArticle(page, name, 3)
  await offerArticle(page, '5')
  const visitor = await openAsVisitor(browser, await takeRequests(page))
  const form = visitor.getByRole('dialog')
  let link = ''
  for (const who of ['kim', 'alex', 'sam']) {
    await visitor.getByRole('button', { name: t('sales.requests.interestedIn', { name }), exact: true }).click()
    await form.locator('input[name=name]').fill(who)
    await form.locator('input[name=email]').fill(`${who}${Date.now()}@example.org`)
    await form.locator('button[type=submit]').click()
    link = await form.getByRole('textbox', { name: t('visitorRequests.link') }).inputValue()
    await form.getByRole('switch', { name: t('visitorRequests.remember') }).click()
    await button(visitor, 'visitorRequests.done').click()
    await expect(form).toHaveCount(0)
  }
  const remembered = visitor.locator('section').filter({ hasText: t('visitorRequests.remembered') })
  const rows = remembered.getByRole('listitem')
  await expect(rows).toHaveCount(3)

  // One of them: the question names it.
  const forget = rows.first().getByRole('button', { name: t('visitorRequests.forgetNamed', { name }), exact: true })
  await forget.click()
  await expect(question(visitor).getByRole('heading', { name: t('visitorRequests.forgetQuestion.title'), exact: true })).toBeVisible()
  await expect(question(visitor)).toContainText(t('visitorRequests.forgetQuestion.textNamed', { name }))
  await expectNoSidewaysScrolling(visitor)
  await look(visitor, 'visitor-forget')
  await keep(visitor)
  await expect(rows).toHaveCount(3)
  await forget.click()
  await goAhead(visitor, 'visitorRequests.forgetQuestion.action')
  await expect(rows).toHaveCount(2)

  // All of them.
  await button(visitor, 'visitorRequests.forgetAll').click()
  await expect(question(visitor).getByRole('heading', { name: t('visitorRequests.forgetAllQuestion.title'), exact: true })).toBeVisible()
  await expect(question(visitor)).toContainText(t('visitorRequests.forgetAllQuestion.text'))
  await look(visitor, 'visitor-forget-all')
  await keep(visitor)
  await expect(rows).toHaveCount(2)
  await button(visitor, 'visitorRequests.forgetAll').click()
  await goAhead(visitor, 'visitorRequests.forgetAll')
  await expect(remembered).toHaveCount(0)

  // The page behind the private link.
  await visitor.goto(link)
  await button(visitor, 'visitorRequests.withdraw').click()
  await expect(question(visitor).getByRole('heading', { name: t('visitorRequests.withdrawQuestion.title'), exact: true })).toBeVisible()
  await expect(question(visitor)).toContainText(t('visitorRequests.withdrawQuestion.text'))
  await expectNoSidewaysScrolling(visitor)
  await look(visitor, 'visitor-withdraw')
  await keep(visitor)
  await expect(button(visitor, 'visitorRequests.withdraw')).toBeVisible()
  await button(visitor, 'visitorRequests.withdraw').click()
  await goAhead(visitor, 'visitorRequests.withdraw')
  await expect(visitor.getByRole('heading', { name: t('visitorRequests.page.withdrawn') })).toBeVisible()
})

test('the page of a collection asks in the same way', async ({ page, browser }) => {
  test.skip(!has('modules/collections/request-items.ts'), 'no loan requests for several items')
  test.setTimeout(60_000)
  await createCollection(page, `Questions ${Date.now()}`, ['Stapler', 'Bicycle pump'])
  const link = await publish(page)
  await allowRequests(page)
  const visitor = await openAsVisitor(browser, link)
  const form = visitor.getByRole('dialog')
  const ask = visitor.getByRole('button', { name: t('collections.requests.askFor', { name: 'Stapler' }), exact: true })
  const cancel = form.getByRole('button', { name: t('collections.cancel'), exact: true })

  await ask.click()
  await cancel.click()
  await expect(form).toHaveCount(0)
  await expect(question(visitor)).toHaveCount(0)

  await ask.click()
  await form.locator('textarea[name=message]').fill('For the weekend')
  await cancel.click()
  await expectDiscardQuestion(visitor)
  await keep(visitor)
  await expect(form.locator('textarea[name=message]')).toHaveValue('For the weekend')
  await form.locator('textarea[name=message]').fill('')

  await form.getByRole('button', { name: t('collections.requests.chooseMore') }).click()
  await visitor.getByRole('button', { name: t('collections.requests.addNamed', { name: 'Bicycle pump' }) }).click()
  await button(visitor, 'visitorRequests.discard').click()
  await expectDiscardQuestion(visitor)
  await look(visitor, 'visitor-discard-collection')
  await keep(visitor)
  await expect(button(visitor, 'collections.requests.continue')).toBeVisible()
  await button(visitor, 'visitorRequests.discard').click()
  await goAhead(visitor, 'visitorRequests.discard')
  await expect(button(visitor, 'collections.requests.continue')).toHaveCount(0)
})
