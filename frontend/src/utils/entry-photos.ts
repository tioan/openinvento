const CHANGED = "openinvento:entry-photos-changed"

/** Tell other parts of the page, for example cards of modules, that the photos of an article changed. */
export function announceEntryPhotos(entry: string) {
  window.dispatchEvent(new CustomEvent(CHANGED, { detail: entry }))
}

/** Calls the listener after each change to the photos of an article. Returns a function that stops it. */
export function onEntryPhotosChange(entry: string, listener: () => void) {
  const handle = (event: Event) => { if ((event as CustomEvent<string>).detail === entry) listener() }
  window.addEventListener(CHANGED, handle)
  return () => window.removeEventListener(CHANGED, handle)
}
