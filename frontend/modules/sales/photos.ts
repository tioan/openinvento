import { useState } from "react"

const STORAGE_KEY = "openinvento:keep-sales-photos"

/** Whether this visitor lets the browser keep photos. Only this browser knows. */
export function useKeepPhotos() {
  const [keep, setKeep] = useState(() => {
    try {
      return localStorage.getItem(STORAGE_KEY) === "1"
    } catch {
      return false
    }
  })
  function change(next: boolean) {
    setKeep(next)
    try {
      if (next) localStorage.setItem(STORAGE_KEY, "1")
      else localStorage.removeItem(STORAGE_KEY)
    } catch {
      // Without storage, the choice lasts until the page is closed.
    }
  }
  return [keep, change] as const
}
