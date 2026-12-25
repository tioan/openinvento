import i18n from "@/i18n"
import { fetchData, getApiUrl } from "@/utils/api/base"

// Modules that were installed on this instance and aren't part of the image. Their prebuilt files come from the
// backend, which only lists enabled ones (backend/modules/external_files.py).

/** public: its module.json lists "public-page". */
type ExternalFrontend = { module: string; base: string; style: boolean; locales: string[]; public: boolean }

/** How long the first page waits for all of them. */
const TIME_LIMIT = 5000

function loadStyle(url: string) {
  return new Promise<void>((resolve, reject) => {
    const link = document.createElement("link")
    link.rel = "stylesheet"
    link.href = url
    link.onload = () => resolve()
    link.onerror = () => reject(new Error(`Could not load ${url}`))
    document.head.appendChild(link)
  })
}

/** Adds the texts of a module below modules.<name>, so it can't change those of core or of other modules. */
async function loadTexts({ module, base }: ExternalFrontend, locale: string) {
  const texts = await fetchData<Record<string, unknown>>(`${base}locales/${locale}.json`)
  i18n.addResourceBundle(locale, "translation", { modules: { [module]: texts } }, true, true)
}

async function loadFrontend(frontend: ExternalFrontend) {
  await Promise.all([
    // All languages, like the texts of core, so that changing the language works at once.
    ...frontend.locales.map((locale) => loadTexts(frontend, locale)),
    frontend.style ? loadStyle(getApiUrl(`${frontend.base}style.css`)) : null,
  ])
  await import(/* @vite-ignore */ getApiUrl(`${frontend.base}index.js`))
}

/**
 * Not with fetchData(), because every page asks for this, also the public ones. A proxy with single sign-on in front of
 * the app may only let visitors see those pages and send this request to its login. Then there is nothing to load, and
 * the page must open without asking them to sign in.
 */
async function loadList(): Promise<ExternalFrontend[]> {
  const response = await fetch(getApiUrl("/api/modules/external/"), { credentials: "include", redirect: "manual" })
  if (response.type === "opaqueredirect") return []
  if (!response.ok) throw new Error(`The list of external modules could not be loaded (${response.status}).`)
  return ((await response.json()) as { modules: ExternalFrontend[] }).modules
}

async function loadAll() {
  const modules = await loadList()
  if (modules.length === 0) return
  // In a file of its own, so that instances without external modules don't load it.
  const { provideModuleApi } = await import("./module-host")
  provideModuleApi(modules.filter((frontend) => frontend.public).map((frontend) => frontend.module))
  await Promise.all(modules.map((frontend) => loadFrontend(frontend).catch((error: unknown) => {
    console.error(`Module "${frontend.module}" could not be loaded`, error)
  })))
}

/**
 * Loads the external modules, which register their pages and components like the ones in the image. Never fails and
 * never takes longer than TIME_LIMIT, so that a broken module doesn't leave an empty page.
 */
export async function loadExternalModules() {
  let timer = 0
  const limit = new Promise<void>((resolve) => {
    timer = window.setTimeout(() => {
      console.error("External modules took too long to load.")
      resolve()
    }, TIME_LIMIT)
  })
  await Promise.race([loadAll().catch(console.error), limit])
  window.clearTimeout(timer)
}
