import { useEffect, useEffectEvent, useState } from "react"

import { subscribeToArticleQuantity } from "@/utils/article-quantity"

/**
 * Loads something that depends on the entries of the inventory, and again whenever they or `key` change. The old
 * answer stays until the new one is there. Only the answer to the latest request counts.
 */
export function useReloading<T>(load: () => Promise<T>, key: unknown = null) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<unknown>(null)
  const request = useEffectEvent(load)

  useEffect(() => {
    let latest = 0
    const reload = () => {
      const own = ++latest
      request().then((loaded) => {
        if (own !== latest) return
        setData(loaded)
        setError(null)
      }).catch((err: unknown) => {
        if (own === latest) setError(err)
      })
    }
    reload()
    window.addEventListener("openinvento:inventory-moved", reload)
    const unsubscribe = subscribeToArticleQuantity(reload)
    return () => {
      latest = -1
      window.removeEventListener("openinvento:inventory-moved", reload)
      unsubscribe()
    }
  }, [key])

  return { data, setData, error }
}
