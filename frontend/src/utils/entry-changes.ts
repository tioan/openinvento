/** Tell other parts of the page about changes to an entry that are saved at once, separately from its form. */
function entryChange(type: string) {
  return {
    announce(entry: string) {
      window.dispatchEvent(new CustomEvent(type, { detail: entry }))
    },
    /** Calls the listener after each change to this entry. Returns a function that stops it. */
    listen(entry: string, listener: () => void) {
      const handle = (event: Event) => { if ((event as CustomEvent<string>).detail === entry) listener() }
      window.addEventListener(type, handle)
      return () => window.removeEventListener(type, handle)
    },
  }
}

export const photosChange = entryChange("openinvento:entry-photos-changed")
export const attachmentsChange = entryChange("openinvento:entry-attachments-changed")
export const labelChange = entryChange("openinvento:entry-label-changed")
