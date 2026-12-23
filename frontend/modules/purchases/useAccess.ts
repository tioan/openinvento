import { useEffect, useState } from "react"

import { purchasesApi, type Access } from "./api"

/** What the member may do in the inventory; null while it loads. */
export function useAccess(inventory: string) {
  const [access, setAccess] = useState<Access | null>(null)
  const [error, setError] = useState<unknown>(null)
  useEffect(() => {
    let active = true
    purchasesApi.access(inventory).then((loaded) => {
      if (active) setAccess(loaded)
    }).catch((err: unknown) => {
      if (active) setError(err)
    })
    return () => { active = false }
  }, [inventory])
  return { access, setAccess, error }
}
