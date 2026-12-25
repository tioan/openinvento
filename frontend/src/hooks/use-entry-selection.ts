import { createContext, useContext, useEffect, useState } from "react"

import { useAccess } from "@/hooks/use-can"
import { getListActionRegistrations, type EntryType, type ListActionRegistration } from "@/slots/slot-manager"
import { getModulesUsing, MODULES_CHANGED_EVENT } from "@/utils/api/modules"

type EntrySelection = {
  /** Whether entries are being selected at the moment. */
  active: boolean
  /** Whether there is an action for entries of this type. */
  canSelect: (type: EntryType) => boolean
  isSelected: (uuid: string) => boolean
  /** With `extend`, everything between the last one and this one gets the same state. */
  toggle: (uuid: string, extend?: boolean) => void
  /** Starts selecting with this entry. */
  start: (uuid: string) => void
}

/** What the cards of a list with a selection need to know. Null where nothing can be selected. */
export const EntrySelectionContext = createContext<EntrySelection | null>(null)

export type CardSelection = { uuid: string; selected: boolean; toggle: (extend?: boolean) => void }

/** The checkbox of a card, or null while nothing is being selected or the card can't be. */
export function useCardSelection(uuid: string | undefined, type: EntryType): CardSelection | null {
  const selection = useContext(EntrySelectionContext)
  if (!selection?.active || !uuid || !selection.canSelect(type)) return null
  return { uuid, selected: selection.isSelected(uuid), toggle: (extend) => selection.toggle(uuid, extend) }
}

/** Starts the selection with a card. Undefined if that isn't possible or the selection is on already. */
export function useSelectionStart(uuid: string | undefined, type: EntryType) {
  const selection = useContext(EntrySelectionContext)
  if (!selection || selection.active || !uuid || !selection.canSelect(type)) return undefined
  return () => selection.start(uuid)
}

export function useIsSelecting() {
  return useContext(EntrySelectionContext)?.active ?? false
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
