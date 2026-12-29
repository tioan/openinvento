import { useEffect, useState } from "react"

import { collectionsApi, type KitCandidate } from "./api"

/**
 * The kits somebody who edits a collection can add to it. Empty while the inventory has none, or the loans module is off.
 * `known` once it is clear whether there are any: nobody else is offered kits to add.
 */
export function useKitCandidates(uuid: string, canEdit: boolean) {
  const [candidates, setCandidates] = useState<KitCandidate[]>([])
  const [settled, setSettled] = useState(false)

  useEffect(() => {
    if (!canEdit) return
    let active = true
    collectionsApi.kitCandidates(uuid)
      .then((loaded) => { if (active) setCandidates(loaded) })
      // Without them the kits that are already in the collection still show.
      .catch(() => undefined)
      .finally(() => { if (active) setSettled(true) })
    return () => { active = false }
  }, [uuid, canEdit])

  return { candidates, known: settled || !canEdit }
}
