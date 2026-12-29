import { useMemo, useSyncExternalStore } from "react"

// The page loads each request, so this stays well below the server's rate limit.
const MAX_REMEMBERED = 20

function parse(stored: string): string[] {
  try {
    const value: unknown = JSON.parse(stored)
    return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string" && /^[\w-]+$/.test(item)) : []
  } catch {
    return []
  }
}

export type RequestStore = ReturnType<typeof createRequestStore>

/**
 * The private links of requests that a visitor chose to keep in this browser, below a key per kind of request. Not a
 * cookie: that would send the tokens to the server with every request, which keeps only their hashes on purpose.
 */
export function createRequestStore(storageKey: string) {
  const changedEvent = `${storageKey}-changed`

  function read() {
    try {
      return window.localStorage.getItem(storageKey) ?? "[]"
    } catch {
      return "[]"
    }
  }

  /** Returns whether it worked: the browser can refuse to store anything. */
  function store(tokens: string[]) {
    try {
      if (tokens.length) window.localStorage.setItem(storageKey, JSON.stringify(tokens))
      else window.localStorage.removeItem(storageKey)
    } catch {
      return false
    }
    window.dispatchEvent(new Event(changedEvent))
    return true
  }

  function subscribe(onChange: () => void) {
    window.addEventListener(changedEvent, onChange)
    // Changes made in other tabs.
    window.addEventListener("storage", onChange)
    return () => {
      window.removeEventListener(changedEvent, onChange)
      window.removeEventListener("storage", onChange)
    }
  }

  return {
    /** The newest comes first; beyond the limit the oldest is dropped. */
    remember: (token: string) => store([token, ...parse(read()).filter((other) => other !== token)].slice(0, MAX_REMEMBERED)),
    /** Only forgets the link in this browser, the request itself stays. */
    forget: (token: string) => {
      const tokens = parse(read())
      return !tokens.includes(token) || store(tokens.filter((other) => other !== token))
    },
    forgetAll: () => store([]),
    useTokens: () => {
      const stored = useSyncExternalStore(subscribe, read)
      return useMemo(() => parse(stored), [stored])
    },
  }
}
