import { useMemo, useSyncExternalStore } from "react"

// The private links of requests that a visitor chose to keep in this browser. Not a cookie: that would send the
// tokens to the server with every request, which keeps only their hashes on purpose.
const STORAGE_KEY = "openinvento:remembered-loan-requests"
const CHANGED_EVENT = "openinvento:remembered-loan-requests-changed"
// The page loads each request, so this stays well below the server's rate limit.
const MAX_REMEMBERED = 20

function readStorage() {
  try {
    return window.localStorage.getItem(STORAGE_KEY) ?? "[]"
  } catch {
    return "[]"
  }
}

function parse(stored: string): string[] {
  try {
    const value: unknown = JSON.parse(stored)
    return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string" && /^[\w-]+$/.test(item)) : []
  } catch {
    return []
  }
}

/** Returns whether it worked: the browser can refuse to store anything. */
function store(tokens: string[]) {
  try {
    if (tokens.length) window.localStorage.setItem(STORAGE_KEY, JSON.stringify(tokens))
    else window.localStorage.removeItem(STORAGE_KEY)
  } catch {
    return false
  }
  window.dispatchEvent(new Event(CHANGED_EVENT))
  return true
}

/** The newest comes first; beyond the limit the oldest is dropped. */
export function rememberRequest(token: string) {
  return store([token, ...parse(readStorage()).filter((other) => other !== token)].slice(0, MAX_REMEMBERED))
}

/** Only forgets the link in this browser, the request itself stays. */
export function forgetRequest(token: string) {
  const tokens = parse(readStorage())
  return !tokens.includes(token) || store(tokens.filter((other) => other !== token))
}

export function forgetAllRequests() {
  return store([])
}

function subscribe(onChange: () => void) {
  window.addEventListener(CHANGED_EVENT, onChange)
  // Changes made in other tabs.
  window.addEventListener("storage", onChange)
  return () => {
    window.removeEventListener(CHANGED_EVENT, onChange)
    window.removeEventListener("storage", onChange)
  }
}

export function useRememberedRequests() {
  const stored = useSyncExternalStore(subscribe, readStorage)
  return useMemo(() => parse(stored), [stored])
}
