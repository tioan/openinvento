import { expect, test } from '@playwright/test'

// The other tests work without the service worker.
test.use({ serviceWorkers: 'allow' })

test('browsers can install the app', async ({ page }) => {
  await page.goto('/')
  const address = await page.locator('link[rel=manifest]').getAttribute('href')
  const response = await page.request.get(address ?? '')
  expect(response.ok()).toBe(true)
  const manifest = await response.json()
  expect(manifest).toMatchObject({ name: 'OpenInvento', display: 'standalone', start_url: '/app' })

  // Browsers ask for one icon of each size.
  const sizes = await page.evaluate((icons: { src: string }[]) => Promise.all(icons.map(async ({ src }) => {
    const image = new Image()
    image.src = `/${src}`
    await image.decode()
    return `${image.naturalWidth}x${image.naturalHeight}`
  })), manifest.icons)
  expect(sizes).toEqual(manifest.icons.map((icon: { sizes: string }) => icon.sizes))
  expect(sizes).toEqual(expect.arrayContaining(['192x192', '512x512']))
})

test('the service worker serves the app and leaves the backend alone', async ({ page, context }) => {
  await page.goto('/app/search')
  await page.evaluate(() => navigator.serviceWorker.ready)
  // It takes over pages that open from now on.
  await page.reload()
  await expect.poll(() => page.evaluate(() => navigator.serviceWorker.controller?.state)).toBe('activated')

  // Without the exception in pwa.config.ts, these addresses would show the start page of the app.
  const health = await page.goto('/api/health')
  expect(health?.fromServiceWorker()).toBe(false)
  expect(health?.headers()['content-type']).toContain('application/json')
  const picture = await page.goto('/media/not-there.png')
  expect(picture?.fromServiceWorker()).toBe(false)
  expect(picture?.status()).toBe(404)

  await context.setOffline(true)
  try {
    const search = await page.goto('/app/search')
    expect(search?.fromServiceWorker()).toBe(true)
    await expect(page.locator('#root')).not.toBeEmpty()
  } finally {
    await context.setOffline(false)
  }
})
