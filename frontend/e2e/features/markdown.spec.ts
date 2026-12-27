import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { expectFitsOnPhone } from './helpers.ts'

test.skip(!has('src/components/ui/markdown-renderer.tsx'), 'no Markdown renderer')

const field = 'src/components/ui/markdown-field.tsx'
const source = [
  '# Manual',
  '**Attention**: hot. Size 10*20*30 cm, file my_file_name.pdf',
  '',
  '1995. from the flea market',
  '',
  '| part | qty |',
  '|------|----:|',
  '| M3_x_10 | 4 |',
  '',
  '- [x] tested',
  '[guide](https://example.org/guide) [away](//evil.example) ![photo](https://example.org/photo.png)',
  '<img src=x onerror=alert(1)>',
].join('\n')

async function createArticle(page: Page, description: string): Promise<string> {
  await page.goto('/app/areas')
  const token = (await page.context().cookies()).find((cookie) => cookie.name === 'csrftoken')?.value ?? ''
  const [inventory] = await (await page.request.get('/api/inventories/')).json()
  const response = await page.request.post('/api/entries/', {
    headers: { 'X-CSRFToken': token, Referer: page.url() },
    multipart: { type: 'article', name: `Markdown ${Date.now()}`, inventory: inventory.uuid, quantity: '1', description },
  })
  expect(response.status()).toBe(201)
  return (await response.json()).uuid
}

const storedDescription = async (page: Page, article: string): Promise<string> =>
  (await (await page.request.get(`/api/entries/${article}/`)).json()).description.replaceAll('\r\n', '\n')

/** The description as the article page shows it. */
const rendered = (page: Page) => page.getByRole('group', { name: t('articles.page.fields.description') })
const textarea = (page: Page) => page.locator('textarea[name=description]')
const editButton = (page: Page) => page.getByRole('button', { name: t('markdown.edit'), exact: true })
const save = (page: Page) => page.locator('button[form=article-details-form]').click()

test('a description is shown rendered, and saving without editing keeps it', async ({ page }) => {
  test.skip(!has(field), 'no Markdown field')
  const article = await createArticle(page, source)
  const foreign: string[] = []
  page.on('request', (request) => { if (/example\.org|evil\.example/.test(request.url())) foreign.push(request.url()) })
  let dialogs = 0
  page.on('dialog', (dialog) => { dialogs += 1; void dialog.dismiss() })

  await page.goto(`/app/articles/${article}`)
  const view = rendered(page)
  await expect(view.getByRole('heading', { name: 'Manual' })).toBeVisible()
  await expect(view.locator('strong')).toHaveText('Attention')
  await expect(view).toContainText('Size 10*20*30 cm, file my_file_name.pdf')
  await expect(view.locator('ol')).toHaveAttribute('start', '1995')
  await expect(view.getByRole('cell', { name: 'M3_x_10' })).toBeVisible()
  await expect(view.getByRole('checkbox')).toBeChecked()
  await expect(view).toContainText('[away](//evil.example)')
  await expect(view).toContainText('<img src=x onerror=alert(1)>')
  await expect(view.locator('img')).toHaveCount(0)
  await expect(view.getByRole('link')).toHaveText(['guide', 'photo'])
  await expect(view.getByRole('link', { name: 'guide' })).toHaveAttribute('target', '_blank')
  await expect(view.getByRole('link', { name: 'guide' })).toHaveAttribute('rel', 'noopener noreferrer')
  await expect(textarea(page)).toBeHidden()
  await expectFitsOnPhone(page)

  await save(page)
  await expect(page).not.toHaveURL(/\/articles\//)
  expect(await storedDescription(page, article)).toBe(source)
  expect(foreign).toEqual([])
  expect(dialogs).toBe(0)
})

test('edit a description, preview it and save from the preview', async ({ page }) => {
  test.skip(!has(field), 'no Markdown field')
  const article = await createArticle(page, 'old text')

  await page.goto(`/app/articles/${article}`)
  await editButton(page).click()
  await expect(textarea(page)).toBeFocused()
  await expect(textarea(page)).toHaveValue('old text')
  await textarea(page).fill('new **text**')
  await page.getByRole('tab', { name: t('markdown.preview') }).click()
  await expect(page.getByRole('tabpanel').locator('strong')).toHaveText('text')
  await expect(textarea(page)).toBeHidden()

  // The textarea is hidden now. The form still has to send what was typed.
  await save(page)
  await expect(page).not.toHaveURL(/\/articles\//)
  expect(await storedDescription(page, article)).toBe('new **text**')
})

test('an article without a description starts with the textarea', async ({ page }) => {
  test.skip(!has(field), 'no Markdown field')
  const article = await createArticle(page, '')

  await page.goto(`/app/articles/${article}`)
  await expect(textarea(page)).toBeVisible()
  await expect(editButton(page)).toHaveCount(0)
  await page.getByRole('tab', { name: t('markdown.preview') }).click()
  await expect(page.getByRole('tabpanel')).toHaveText(t('markdown.previewEmpty'))
})

test('write a description when creating an article', async ({ page }) => {
  test.skip(!has(field), 'no Markdown field')
  const name = `Markdown new ${Date.now()}`

  await page.goto('/app/areas')
  await page.getByRole('heading', { name: 'Garage', exact: true }).click()
  await expect(page).toHaveURL(/\/app\/areas\/[0-9a-f-]+$/)
  await page.locator('[data-floating-create-button] > button').click()
  await page.locator('[data-floating-create-button] a[href$="/articles/new"]').click()
  await page.locator('input[name=name]').fill(name)
  await textarea(page).fill('- one\n- two')
  await page.getByRole('tab', { name: t('markdown.preview') }).click()
  await expect(page.getByRole('tabpanel').getByRole('listitem')).toHaveText(['one', 'two'])
  await page.locator('button[form=article-create-form]').click()

  await page.getByRole('heading', { name, exact: true }).click()
  await expect(rendered(page).getByRole('listitem')).toHaveText(['one', 'two'])
})

test('long and deeply nested texts are shown as written', async ({ page }) => {
  test.skip(!has(field), 'no Markdown field')
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))

  await page.goto('/app/areas')
  await page.getByRole('heading', { name: 'Garage', exact: true }).click()
  await page.locator('[data-floating-create-button] > button').click()
  await page.locator('[data-floating-create-button] a[href$="/articles/new"]').click()
  const preview = page.getByRole('tabpanel')
  const show = async (text: string) => {
    await page.getByRole('tab', { name: t('markdown.write') }).click()
    await textarea(page).fill(text)
    await page.getByRole('tab', { name: t('markdown.preview') }).click()
  }

  await show('**a** '.repeat(1700))
  await expect(preview).toContainText('**a** **a**')
  await expect(preview.locator('strong')).toHaveCount(0)

  // 5000 nested quotes overflow the stack of the parser.
  for (const text of ['> '.repeat(5000), '1. '.repeat(3300)]) {
    await show(`${text}end`)
    await expect(preview).toContainText(`${text}end`)
  }

  await show('**still** works')
  await expect(preview.locator('strong')).toHaveText('still')
  expect(errors).toEqual([])
})

test('AI chat answers are rendered', async ({ page }) => {
  await page.route('**/api/modules/', (route) => route.fulfill({ json: { modules: ['ai_assistant'], uses: { ai_assistant: ['page'] } } }))
  await page.route('**/api/ai_assistant/inventories/*/settings/', (route) =>
    route.fulfill({ json: { enabled: true, provider: 'test', quick_creation_enabled: false, quick_creation_provider: null } }))
  await page.route('**/api/ai_assistant/chat/', (route) =>
    route.fulfill({ json: { reply: '| a | b |\n|---|---|\n| 1 | 2 |', entries: [] } }))

  await page.goto('/app/ai-chat')
  await page.locator('main form textarea').fill('a table, please')
  await page.locator('main form button[type=submit]').click()
  await expect(page.getByRole('main').getByRole('cell', { name: '2' })).toBeVisible()
})
