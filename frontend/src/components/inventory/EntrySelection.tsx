import { useRef, useState, type ReactNode } from "react"
import { useTranslation } from "react-i18next"
import { ListChecks, X } from "lucide-react"

import { bulkActions } from "@/components/bulk/actions"
import { otherInventories } from "@/components/bulk/other-inventories"
import { SelectionActions, type SelectionAction } from "@/components/bulk/SelectionActions"
import { Button } from "@/components/ui/button"
import { useAccess } from "@/hooks/use-can"
import { EntrySelectionContext, useListActions } from "@/hooks/use-entry-selection"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import type { EntryType, ListActionEntry, ListActionResult } from "@/slots/slot-manager"
import { MAX_BULK_ENTRIES } from "@/utils/api/bulk"

const PLACES: EntryType[] = ["area", "shelf"]

/** The IDs from one entry to another in the order on the screen, which can have several sections. */
function idsBetween(from: string, to: string) {
  const ids = [...document.querySelectorAll<HTMLInputElement>("input[data-entry-checkbox]")].map(({ value }) => value)
  const ends = [ids.indexOf(from), ids.indexOf(to)]
  return ends.includes(-1) ? [to] : ids.slice(Math.min(...ends), Math.max(...ends) + 1)
}

/**
 * Lets people select entries in the list inside, for the actions of OpenInvento and those that modules register.
 * Without any action it only shows the list.
 *
 * `entries` are the ones whose cards are shown at the moment. An action never gets one that somebody can't see,
 * for example because of a filter that was set afterwards.
 *
 * `matching` has the IDs of those that "Select all" takes. With a filter, a list also shows boxes that don't match, as
 * the place of an entry that does. They can only be selected one by one. The same goes for areas and shelves in a list
 * that also has something else: hardly any action is for both.
 *
 * `places` is for lists where areas and shelves are entries like any other, so "Select all" takes them as well.
 *
 * `preselected` has IDs that are selected as soon as they come, without a click on "Select".
 *
 * `without` is the ID of an action of OpenInvento that makes no sense here.
 *
 * `lead` is the key of a module action that the list is mainly for, such as "collections:remove": it comes first and
 * has a button of its own, and the bar is wider for it. With `deleteLast`, deleting has none and comes last, where it is not taken for such an
 * action.
 *
 * `found` is for the results of a search: how many there are, and how to load all of them into the list.
 */
export function EntrySelection({ entries, matching, places = false, preselected, without, lead, deleteLast = false, found, children }: {
  entries: ListActionEntry[]
  matching?: ReadonlySet<string>
  places?: boolean
  preselected?: ReadonlySet<string>
  without?: string
  lead?: string
  deleteLast?: boolean
  found?: { count: number; loadAll: (max: number) => Promise<ListActionEntry[]> }
  children: ReactNode
}) {
  const { t } = useTranslation()
  const can = useAccess()
  const moduleActions = useListActions()
  const [active, setActive] = useState(false)
  const [chosen, setChosen] = useState<ReadonlySet<string>>(new Set())
  const [running, setRunning] = useState<string | null>(null)
  const [result, setResult] = useState<ListActionResult | null>(null)
  const [loading, setLoading] = useState(false)
  const [loadError, setLoadError] = useState("")
  // Where a click with the shift key begins.
  const last = useRef<string | null>(null)

  const [seen, setSeen] = useState<ReadonlySet<string>>(new Set())
  if (preselected && preselected !== seen) {
    const fresh = [...preselected].filter((uuid) => !seen.has(uuid))
    setSeen(preselected)
    if (fresh.length > 0) {
      setActive(true)
      setChosen(new Set([...chosen, ...fresh]))
    }
  }

  const { inventories, selectedInventoryUuid } = useSelectedInventory()
  const hasOtherInventory = otherInventories(inventories, selectedInventoryUuid).length > 0
  const coreActions = bulkActions.filter(({ id, action = "edit", needsOtherInventory }) =>
    id !== without && can(action) && (!needsOtherInventory || hasOtherInventory))
  const types = new Set([...coreActions, ...moduleActions].flatMap(({ entryTypes }) => entryTypes))
  const selectable = entries.filter(({ type }) => types.has(type))
  const selected = selectable.filter(({ uuid }) => chosen.has(uuid))
  const withPlaces = places || selectable.every(({ type }) => PLACES.includes(type))
  const notYetSelected = selectable.filter(({ uuid, type }) =>
    !chosen.has(uuid) && (!matching || matching.has(uuid)) && (withPlaces || !PLACES.includes(type)))

  function problemOf(entryTypes: EntryType[], max = Infinity) {
    const wrong = [...new Set(selected.map(({ type }) => type))].filter((type) => !entryTypes.includes(type))
    if (wrong.length > 0) return t("inventory.selection.notFor", { types: wrong.map((type) => t(`inventory.selection.types.${type}`)).join(", ") })
    return selected.length > max ? t("inventory.selection.tooMany", { max }) : ""
  }
  const actions: SelectionAction[] = [
    ...coreActions.map(({ id, labelKey, icon, entryTypes, primary = false, destructive = false }) => ({
      key: id, label: t(labelKey), icon, primary: primary && !(deleteLast && destructive), destructive, problem: problemOf(entryTypes, MAX_BULK_ENTRIES), run: () => setRunning(id),
    })),
    ...moduleActions.map(({ module, id, labelKey, icon, entryTypes }) => ({
      key: `${module}:${id}`, label: t(labelKey), icon, primary: `${module}:${id}` === lead, destructive: false, problem: problemOf(entryTypes), run: () => setRunning(`${module}:${id}`),
    })),
  ]
  // Sorting keeps the order of the others.
  const rank = ({ key, destructive }: SelectionAction) => key === lead ? 0 : deleteLast && destructive ? 2 : 1
  actions.sort((first, second) => rank(first) - rank(second))
  // The buttons have no room for it, the menu shows it with the action.
  const problems = actions.filter(({ primary, problem }) => primary && problem)
  const Action = (coreActions.find(({ id }) => id === running) ?? moduleActions.find(({ module, id }) => `${module}:${id}` === running))?.component

  const context = {
    active,
    canSelect: (type: EntryType) => types.has(type),
    isSelected: (uuid: string) => chosen.has(uuid),
    toggle: (uuid: string, extend = false) => {
      const isOn = !chosen.has(uuid)
      const uuids = extend && last.current ? idsBetween(last.current, uuid) : [uuid]
      last.current = uuid
      setResult(null)
      setChosen((current) => {
        const next = new Set(current)
        for (const each of uuids) if (isOn) next.add(each); else next.delete(each)
        return next
      })
    },
    start: (uuid: string) => {
      last.current = uuid
      setChosen(new Set([uuid]))
      setActive(true)
    },
  }

  function stop() {
    setActive(false)
    setChosen(new Set())
    setResult(null)
    last.current = null
  }

  async function selectAllFound() {
    setLoading(true)
    setLoadError("")
    setResult(null)
    try {
      const all = await found?.loadAll(MAX_BULK_ENTRIES)
      setChosen(new Set(all?.map(({ uuid }) => uuid)))
    } catch (reason) {
      setLoadError(reason instanceof Error ? reason.message : t("bulk.failed"))
    } finally {
      setLoading(false)
    }
  }

  function finish(done: boolean, changes?: ListActionResult) {
    setRunning(null)
    if (done) stop()
    else if (changes) setResult(changes)
  }

  function deselect(uuids: string[]) {
    const next = new Set(chosen)
    for (const uuid of uuids) next.delete(uuid)
    setChosen(next)
    if (!selected.some(({ uuid }) => next.has(uuid))) setRunning(null)
  }

  // Also while the selection is on: the last selectable entry may just have been filtered out.
  if (selectable.length === 0 && !active) return children

  return (
    <EntrySelectionContext value={context}>
      {!active && <Button type="button" variant="outline" size="sm" className="mb-4 justify-self-start" onClick={() => setActive(true)}>
        <ListChecks />{t("inventory.selection.start")}
      </Button>}
      {children}
      {active && <>
        {/* Keeps the last cards clear of the bar. */}
        <div className="h-28" aria-hidden="true" />
        <div data-entry-selection data-bottom-bar role="toolbar" aria-label={t("inventory.selection.label")} className={`fixed inset-x-3 bottom-3 z-40 mx-auto grid gap-2 rounded-xl border bg-popover p-3 shadow-lg ${lead ? "max-w-4xl" : "max-w-3xl"}`}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1">
              <Button type="button" variant="ghost" size="icon-sm" aria-label={t("inventory.selection.stop")} title={t("inventory.selection.stop")} onClick={stop}><X /></Button>
              <p role="status" className="text-sm font-medium">{t("inventory.selection.count", { count: selected.length })}</p>
            </div>
            <div className="ml-auto flex flex-wrap items-center justify-end gap-2">
              <Button type="button" variant="ghost" size="sm" disabled={notYetSelected.length === 0} onClick={() => { setResult(null); setChosen(new Set([...selected, ...notYetSelected].map(({ uuid }) => uuid))) }}>
                {t("inventory.selection.all")}
              </Button>
              {found && found.count > entries.length && found.count <= MAX_BULK_ENTRIES && (
                <Button type="button" variant="ghost" size="sm" disabled={loading} onClick={() => void selectAllFound()}>
                  {t("inventory.selection.allFound", { count: found.count })}
                </Button>
              )}
              <SelectionActions actions={actions} disabled={selected.length === 0} />
            </div>
          </div>
          {found && found.count > MAX_BULK_ENTRIES && <p className="text-xs text-muted-foreground">
            {t("inventory.selection.tooManyFound", { max: MAX_BULK_ENTRIES, count: found.count })}
          </p>}
          {loadError && <p role="alert" className="text-sm text-destructive">{loadError}</p>}
          {result && <p aria-live="polite" className="text-sm text-muted-foreground">
            {t("bulk.changed", { count: result.changed })}{result.unchanged > 0 && ` ${t("bulk.unchanged", { count: result.unchanged })}`}
          </p>}
          {problems.map(({ key, label, problem }) => <p key={key} className="text-xs text-muted-foreground max-md:hidden">{label}: {problem}</p>)}
        </div>
      </>}
      {Action && <Action entries={selected} onClose={finish} onDeselect={deselect} />}
    </EntrySelectionContext>
  )
}
