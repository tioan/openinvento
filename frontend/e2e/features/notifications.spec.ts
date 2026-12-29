import { expect, test, type Locator, type Page } from '@playwright/test'
import { has, hasText, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { answerQuestions, button, expectFitsOnBoth, look } from './helpers.ts'
import { expectedSignature, startHttpReceiver, startMailReceiver } from './receivers.ts'

test.skip(!has('modules/notifications/ChannelSettings.tsx'), 'nothing is sent outside of the app')
// What is in the outbox is sent every 5 seconds.
test.slow()

const channels = '/api/outbound-notifications/channels/'
const channelCard = (page: Page, name: string) => page.getByTestId('notification-channel').filter({ hasText: name })
const webhookCard = (page: Page, name: string) => page.getByTestId('webhook').filter({ hasText: name })
const text = (key: string, values?: Record<string, string | number>) => t(`modules.notifications.${key}`, values)
// The signing key of a webhook is in a field with a copy button. Older checkouts print it as plain text.
const keyInField = hasText('modules.notifications.webhooks.key')
const keyOf = (card: Locator) => keyInField ? card.getByRole('textbox', { name: text('webhooks.key'), exact: true }) : card.locator('code')
const readKey = (card: Locator) => keyInField ? keyOf(card).inputValue() : keyOf(card).innerText()

async function enable(page: Page, enabled: boolean) {
  const { enabled_modules: modules } = await call(page, 'GET', '/api/instance-settings/')
  const others = modules.filter((name: string) => name !== 'notifications')
  await call(page, 'PATCH', '/api/instance-settings/', { enabled_modules: enabled ? [...others, 'notifications'] : others })
}

async function openChannels(page: Page) {
  await page.goto('/app/settings')
  await page.getByRole('navigation', { name: t('settings.userTab') }).getByRole('button', { name: text('channels.title') }).click()
}

let receiver: Awaited<ReturnType<typeof startHttpReceiver>>
// What the pages asked. Every question is answered with yes.
let asked: string[]

test.beforeEach(async ({ page }) => {
  receiver = await startHttpReceiver()
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  await enable(page, true)
  asked = await answerQuestions(page, { times: 'all' })
})

test.afterEach(async ({ page }) => {
  for (const { id } of (await call(page, 'GET', channels)).channels) await call(page, 'DELETE', `${channels}${id}/`)
  await receiver.close()
})

test('an administrator has to confirm that data leaves the instance', async ({ page }) => {
  await enable(page, false)
  await page.goto('/app/settings')
  await expect(page.getByRole('navigation', { name: t('settings.userTab') })).toBeVisible()
  await expect(page.getByRole('button', { name: text('channels.title') })).toHaveCount(0)
  await page.getByRole('button', { name: t('settings.admin.modules.title') }).click()
  const name = t('modules.notifications.name')
  // Not the label of a field, which had the same key once.
  expect(name).not.toBe(t('modules.notifications.nameLabel'))
  await page.getByRole('switch', { name }).click()
  await expect(page.getByRole('switch', { name })).toBeChecked()
  expect(asked).toEqual([t('settings.admin.modules.outboundConfirm', { name })])
  await expectFitsOnBoth(page)
  await openChannels(page)
  await expect(page.locator('#channel-url')).toBeVisible()
  await expectFitsOnBoth(page)
})

test('add, test, change and delete a service', async ({ page }) => {
  await openChannels(page)
  const secret = 'marker-of-the-password'
  await page.locator('#channel-name').fill('My phone')
  await page.locator('#channel-url').fill('not a service')
  await button(page, 'modules.notifications.addService').click()
  await expect(page.getByRole('alert')).toHaveText(text('errors.unknown_service'))
  await page.locator('#channel-url').fill(`json://me:${secret}@127.0.0.1:${receiver.port}/first`)
  await button(page, 'modules.notifications.addService').click()

  const card = channelCard(page, 'My phone')
  await expect(card).toContainText('127.0.0.1')
  await expect(page.locator('#channel-url')).toHaveValue('')
  await expect(page.locator('main')).not.toContainText(secret)
  await card.getByRole('button', { name: text('sendTest') }).click()
  await expect(card.getByRole('status')).toHaveText(text('testRunning'))
  await expect(card.getByRole('status')).toHaveText(text('testSent'), { timeout: 20_000 })
  expect(receiver.requests.map(({ path }) => path)).toEqual(['/first'])
  await expectFitsOnBoth(page)

  await card.getByRole('button', { name: text('changeUrl') }).click()
  await card.getByRole('textbox', { name: text('newUrl') }).fill(`json://127.0.0.1:${receiver.port}/second`)
  await expectFitsOnBoth(page)
  await card.getByRole('button', { name: t('save') }).click()
  await expect(card.getByRole('textbox')).toHaveCount(0)
  await card.getByRole('button', { name: text('sendTest') }).click()
  await expect(card.getByRole('status')).toHaveText(text('testSent'), { timeout: 20_000 })
  expect(receiver.requests.map(({ path }) => path)).toEqual(['/first', '/second'])

  const lowStock = card.getByRole('checkbox', { name: text('kinds.low_stock') })
  await lowStock.click()
  await expect(lowStock).not.toBeChecked()
  const enabled = card.getByRole('switch')
  await enabled.click()
  await expect(enabled).not.toBeChecked()
  await openChannels(page)
  await expect(lowStock).not.toBeChecked()
  await expect(enabled).not.toBeChecked()

  await card.getByRole('button', { name: t('actions.delete') }).click()
  await look(page, 'question-delete-channel')
  await expect(card).toHaveCount(0)
  if (hasText('modules.notifications.deleteQuestion.title')) {
    expect(asked.at(-1)).toContain(text('deleteQuestion.title'))
    expect(asked.at(-1)).toContain(text('deleteQuestion.text', { name: 'My phone' }))
  }
})

test('a test that is refused says why', async ({ page }) => {
  await openChannels(page)
  await page.locator('#channel-name').fill('Router')
  // Not in NOTIFICATIONS_ALLOWED_NETWORKS. The connection is refused before it is made.
  await page.locator('#channel-url').fill('json://10.255.255.1/')
  await button(page, 'modules.notifications.addService').click()
  const card = channelCard(page, 'Router')
  await card.getByRole('button', { name: text('sendTest') }).click()
  await expect(card.getByRole('status')).toHaveText(text('errors.target_not_allowed'), { timeout: 20_000 })
  await expectFitsOnBoth(page)
})

test('get notifications by email', async ({ page }) => {
  const mail = await startMailReceiver()
  try {
    await openChannels(page)
    const addEmail = button(page, 'modules.notifications.addEmail')
    await expect(page.getByText(text('errors.account_without_email'))).toBeVisible()
    await expect(addEmail).toBeDisabled()
    const { user } = await call(page, 'GET', '/api/me/')
    await call(page, 'PATCH', `/api/users/${user.uuid}/`, { email: 'me@example.org' })
    await openChannels(page)
    await addEmail.click()
    const card = channelCard(page, 'me@example.org')
    await expect(addEmail).toHaveCount(0)
    await card.getByRole('button', { name: text('sendTest') }).click()
    await expect(card.getByRole('status')).toHaveText(text('testSent'), { timeout: 20_000 })
    expect(mail.messages).toHaveLength(1)
    expect(mail.messages[0]).toContain('To: me@example.org')
    expect(mail.messages[0]).toContain('From: openinvento@example.org')
    await expectFitsOnBoth(page)
  } finally {
    await mail.close()
  }
})

test('the page says when nothing is sent at the moment', async ({ page }) => {
  await page.route(`**${channels}`, async (route) => {
    const response = await route.fetch()
    await route.fulfill({ response, json: { ...await response.json(), sender_running: false } })
  })
  await openChannels(page)
  await expect(page.getByRole('alert')).toHaveText(text('errors.sender_not_running'))
  await expectFitsOnBoth(page)
})

test.describe('webhooks', () => {
  test.skip(!has('modules/notifications/WebhookSettings.tsx'), 'there are no webhooks')

  let fixtures: Fixtures
  const list = () => `/api/outbound-notifications/inventories/${fixtures.inventory}/webhooks/`

  async function addWebhook(page: Page, name: string) {
    await page.goto('/app/inventory-settings')
    await page.getByRole('button', { name: text('webhooks.title') }).click()
    await expect(page).toHaveURL(/\/inventory-settings\/webhooks$/)
    await page.locator('#webhook-name').fill(name)
    await page.locator('#webhook-url').fill(`http://127.0.0.1:${receiver.port}/hook?token=marker-of-the-token`)
    await page.locator('main form').filter({ has: page.locator('#webhook-url') }).locator('button[type=submit]').click()
    await expect(webhookCard(page, name)).toBeVisible()
    return webhookCard(page, name)
  }

  test.beforeEach(async ({ page }) => { fixtures = new Fixtures(page, (await selectedInventory(page)).uuid) })
  test.afterEach(async ({ page }) => {
    await fixtures.remove()
    for (const { id } of (await call(page, 'GET', list())).webhooks) await call(page, 'DELETE', `${list()}${id}/`)
  })

  test('add, test, send again and delete a webhook', async ({ page }) => {
    const card = await addWebhook(page, 'Home Assistant')
    const key = await readKey(card)
    if (keyInField) await expect(card.getByRole('button', { name: text('webhooks.copyKey'), exact: true })).toBeVisible()
    await expect(card).not.toContainText('marker-of-the-token')
    await expectFitsOnBoth(page)

    receiver.answers.push(404)
    await card.getByRole('button', { name: text('sendTest') }).click()
    const deliveries = card.getByTestId('webhook-deliveries').getByRole('listitem')
    await expect(deliveries).toHaveCount(1)
    await expect(deliveries.first()).toContainText('(404)', { timeout: 20_000 })
    await deliveries.first().getByRole('button', { name: text('webhooks.sendAgain') }).click()
    await expect(deliveries).toHaveCount(2)
    await expect(deliveries.first()).toContainText('(200)', { timeout: 20_000 })
    await expectFitsOnBoth(page)

    expect(receiver.requests).toHaveLength(2)
    const [first, second] = receiver.requests
    expect(first.path).toBe('/hook?token=marker-of-the-token')
    for (const request of receiver.requests) expect(request.headers['x-openinvento-signature']).toBe(expectedSignature(key, request))
    expect(first.headers['x-openinvento-delivery']).not.toBe(second.headers['x-openinvento-delivery'])

    // The key is only shown once. A new one replaces it at once.
    await page.reload()
    await expect(card).toBeVisible()
    await expect(keyOf(card)).toHaveCount(0)
    await card.getByRole('button', { name: text('webhooks.newKey') }).click()
    await look(page, 'question-new-signing-key')
    await expect(keyOf(card)).toBeVisible()
    if (hasText('modules.notifications.webhooks.newKeyQuestion.title')) expect(asked.at(-1)).toContain(text('webhooks.newKeyQuestion.text'))
    const newKey = await readKey(card)
    expect(newKey).not.toBe(key)
    await card.getByRole('button', { name: text('sendTest') }).click()
    await expect(deliveries).toHaveCount(3)
    await expect(deliveries.first()).toContainText('(200)', { timeout: 20_000 })
    expect(receiver.requests[2].headers['x-openinvento-signature']).toBe(expectedSignature(newKey, receiver.requests[2]))

    await card.getByRole('button', { name: t('actions.delete') }).click()
    await look(page, 'question-delete-webhook')
    await expect(card).toHaveCount(0)
    if (hasText('modules.notifications.webhooks.deleteQuestion.title')) expect(asked.at(-1)).toContain(text('webhooks.deleteQuestion.text', { name: 'Home Assistant' }))
  })

  test('call a webhook when entries change', async ({ page }) => {
    test.skip(!hasText('modules.notifications.kinds.entry_created'), 'there are no events for entries')
    const card = await addWebhook(page, 'Log')
    for (const kind of ['entry_created', 'entry_quantity_changed', 'entry_deleted']) {
      const box = card.getByRole('checkbox', { name: text(`kinds.${kind}`) })
      await expect(box).not.toBeChecked()
      await box.click()
      await expect(box).toBeChecked()
    }
    const name = `Drill ${Date.now()}`
    const uuid = await fixtures.entry(name, { quantity: 3 })
    await page.goto(`/app/articles/${uuid}`)
    await expect(page.locator('input[name=quantity]')).toHaveValue('3')
    await call(page, 'PATCH', `/api/entries/${uuid}/`, { quantity: 2 })
    await fixtures.remove()
    await expect.poll(() => receiver.requests.map(({ body }) => JSON.parse(body).event).sort(), { timeout: 20_000 })
      .toEqual(['entry_created', 'entry_deleted', 'entry_quantity_changed'])
    const created = receiver.requests.map(({ body }) => JSON.parse(body)).find(({ event }) => event === 'entry_created')
    expect(created.entry).toMatchObject({ id: uuid, name, type: 'article' })
    expect(created.link).toContain(`/app/articles/${uuid}`)

    await page.goto('/app/inventory-settings/webhooks')
    await card.getByRole('button', { name: text('webhooks.showDeliveries') }).click()
    await expect(card.getByTestId('webhook-deliveries').getByRole('listitem')).toHaveCount(3)
    await expectFitsOnBoth(page)
  })
})

test('an administrator can switch off own services', async ({ page }) => {
  test.skip(!has('src/components/settings/ModuleSettingsForm.tsx'), 'modules have no settings')
  await page.goto('/app/settings')
  await page.getByRole('button', { name: t('settings.admin.modules.title') }).click()
  await page.getByRole('button', { name: t('settings.moduleSettings.title', { name: t('modules.notifications.name') }) }).click()
  const form = page.locator('form').filter({ has: page.locator('#module-setting-notifications-keep_days') })
  const days = form.locator('#module-setting-notifications-keep_days')
  const own = form.getByRole('switch')
  await expect(days).toHaveValue('7')
  await expect(own).toBeChecked()
  await own.click()
  await days.fill('14')
  await form.locator('button[type=submit]').click()
  await expect(form.getByRole('status')).toHaveText(t('settings.moduleSettings.saved'))
  await expectFitsOnBoth(page)
  try {
    await openChannels(page)
    await expect(page.getByText(text('errors.own_targets_disabled'))).toBeVisible()
    await expect(page.locator('#channel-url')).toHaveCount(0)
    await expectFitsOnBoth(page)
  } finally {
    await call(page, 'PATCH', '/api/modules/notifications/settings/', { allow_own_targets: true, keep_days: 7 })
  }
})
