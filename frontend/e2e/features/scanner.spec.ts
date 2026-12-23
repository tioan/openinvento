import { expect, test, type Page } from '@playwright/test'
import { hasText, t } from '../support.ts'
import { button, expectFitsOnPhone, look } from './helpers.ts'

type Camera = { light?: boolean; refuse?: boolean; /** How many attempts get no answer. */ hanging?: number }
type CameraWindow = Window & {
  camera: { starts: number; light: boolean; tracks: MediaStreamTrack[]; answer: (() => void)[] }
}

/** Replace the camera with a drawn picture. The browser of the tests has neither a camera nor a light. */
async function useCamera(page: Page, options: Camera = {}) {
  await page.addInitScript(({ light, refuse, hanging = 0 }) => {
    const camera: CameraWindow['camera'] = { starts: 0, light: false, tracks: [], answer: [] }
    Object.assign(window, { camera })
    const open = () => {
      const canvas = Object.assign(document.createElement('canvas'), { width: 320, height: 320 })
      const context = canvas.getContext('2d')!
      let shade = 0
      setInterval(() => {
        shade = (shade + 5) % 200
        context.fillStyle = `rgb(${shade}, ${shade}, 120)`
        context.fillRect(0, 0, 320, 320)
      }, 50)
      const stream = canvas.captureStream()
      const [track] = stream.getVideoTracks()
      track.getCapabilities = () => (light ? { torch: true } : {}) as MediaTrackCapabilities
      track.applyConstraints = async (constraints) => {
        if (refuse) throw new DOMException('refused', 'OperationError')
        camera.light = (constraints!.advanced![0] as { torch: boolean }).torch
      }
      camera.tracks.push(track)
      return stream
    }
    navigator.mediaDevices.getUserMedia = () => {
      camera.starts += 1
      if (camera.starts > hanging) return Promise.resolve(open())
      return new Promise((resolve) => camera.answer.push(() => resolve(open())))
    }
  }, options)
}

const camera = <T>(page: Page, read: (camera: CameraWindow['camera']) => T) =>
  page.evaluate(`(${read.toString()})(window.camera)`) as Promise<T>

async function openScanner(page: Page) {
  await page.goto('/app/codemanagement')
  await button(page, 'manageCodes.scan').click()
}

test.describe('light of the camera', () => {
  test.skip(!hasText('scanner.light'), 'This checkout has no light in the scanner')

  test('switch the light on and off', async ({ page }) => {
    await useCamera(page, { light: true })
    await openScanner(page)
    const light = button(page, 'scanner.light')
    await expect(light).toHaveAttribute('aria-pressed', 'false')
    await look(page, 'scanner-light-off')
    await light.click()
    await expect(light).toHaveAttribute('aria-pressed', 'true')
    expect(await camera(page, (it) => it.light)).toBe(true)
    await look(page, 'scanner-light-on')
    await expectFitsOnPhone(page)
    await light.click()
    await expect(light).toHaveAttribute('aria-pressed', 'false')
    expect(await camera(page, (it) => it.light)).toBe(false)
    // Drawing the page again must not start the camera again, the light would go off.
    expect(await camera(page, (it) => it.starts)).toBe(1)
  })

  test('no button without a light', async ({ page }) => {
    await useCamera(page)
    await openScanner(page)
    await expect(page.getByText(t('scanner.description'))).toBeVisible()
    // The scanner asks the camera a second time after a second.
    await page.waitForTimeout(1300)
    await expect(button(page, 'scanner.light')).toHaveCount(0)
  })

  test('say when the light is refused and go on scanning', async ({ page }) => {
    await useCamera(page, { light: true, refuse: true })
    await openScanner(page)
    await button(page, 'scanner.light').click()
    await expect(page.getByRole('alert')).toHaveText(t('scanner.errors.light'))
    await expect(button(page, 'scanner.light')).toHaveAttribute('aria-pressed', 'false')
    await expect(page.getByText(t('scanner.description'))).toBeVisible()
  })
})

test.describe('camera that does not answer', () => {
  test.skip(!hasText('scanner.startAgain'), 'This checkout cannot start the camera again')

  test('start the camera again', async ({ page }) => {
    await useCamera(page, { hanging: 1 })
    await openScanner(page)
    await expect(page.getByText(t('scanner.starting'))).toBeVisible()
    await expect(button(page, 'scanner.startAgain')).toHaveCount(0)
    await expect(button(page, 'scanner.startAgain')).toBeVisible({ timeout: 10_000 })
    await look(page, 'scanner-slow')
    await expectFitsOnPhone(page)
    await button(page, 'scanner.startAgain').click()
    await expect(page.getByText(t('scanner.description'))).toBeVisible()

    // The first attempt answers late: its camera goes off, the second one stays on.
    await page.evaluate(() => (window as unknown as CameraWindow).camera.answer[0]())
    await expect.poll(() => camera(page, (it) => it.tracks.map((track) => track.readyState))).toEqual(['live', 'ended'])
    await expect(page.getByText(t('scanner.description'))).toBeVisible()
  })

  test('switch the camera off when it answers after closing', async ({ page }) => {
    await useCamera(page, { hanging: 1 })
    await openScanner(page)
    await expect(page.getByText(t('scanner.starting'))).toBeVisible()
    await button(page, 'scanner.close').click()
    await expect(button(page, 'manageCodes.scan')).toBeVisible()
    await page.evaluate(() => (window as unknown as CameraWindow).camera.answer[0]())
    await expect.poll(() => camera(page, (it) => it.tracks.map((track) => track.readyState))).toEqual(['ended'])
  })
})
