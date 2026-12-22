import { useState } from "react"

import { getApiUrl } from "@/utils/api/base"

const STORAGE_KEY = "openinvento:keep-sales-photos"

/** The address of a public photo. keep: the browser may use it again without asking the server. */
export function photoUrl(path: string, { small = false, keep = false }) {
  const query = new URLSearchParams({ ...(small && { small: "1" }), ...(keep && { keep: "1" }) }).toString()
  return getApiUrl(query ? `${path}?${query}` : path)
}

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
