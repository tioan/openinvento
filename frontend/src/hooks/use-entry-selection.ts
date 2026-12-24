import { createContext, useContext, useEffect, useState } from "react"

import { useAccess } from "@/hooks/use-can"
import { getListActionRegistrations, type EntryType, type ListActionRegistration } from "@/slots/slot-manager"
import { getModulesUsing, MODULES_CHANGED_EVENT } from "@/utils/api/modules"

type EntrySelection = {
  /** Whether an entry of this type can be selected at the moment. */
  canSelect: (type: EntryType) => boolean
  isSelected: (uuid: string) => boolean
  toggle: (uuid: string) => void
}

/** What the cards of a list need to know while entries are being selected. Null at all other times. */
export const EntrySelectionContext = createContext<EntrySelection | null>(null)

/** The checkbox of a card, or null while nothing is being selected or the card can't be. */
export function useCardSelection(uuid: string | undefined, type: EntryType) {
  const selection = useContext(EntrySelectionContext)
  if (!selection || !uuid || !selection.canSelect(type)) return null
  return { selected: selection.isSelected(uuid), toggle: () => selection.toggle(uuid) }
}

/** The list actions of enabled modules that list "list-actions" in their module.json, as far as the role allows them. */
export function useListActions(): ListActionRegistration[] {
  const can = useAccess()
  const [modules, setModules] = useState<string[]>([])
  useEffect(() => {
    // Without any registration there is nothing to ask for.
    if (getListActionRegistrations().length === 0) return
    let active = true
    const load = () => {
      void getModulesUsing("list-actions")
        .then((found) => { if (active) setModules(found) })
        .catch(() => { if (active) setModules([]) })
    }
    load()
    window.addEventListener(MODULES_CHANGED_EVENT, load)
    return () => { active = false; window.removeEventListener(MODULES_CHANGED_EVENT, load) }
  }, [])
  return getListActionRegistrations().filter(({ module, action = "edit" }) => modules.includes(module) && can(action))
}
