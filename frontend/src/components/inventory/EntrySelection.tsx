import { useRef, useState, type ReactNode } from "react"
import { useTranslation } from "react-i18next"
import { ListChecks, X } from "lucide-react"

import { bulkActions } from "@/components/bulk/actions"
import { SelectionActions, type SelectionAction } from "@/components/bulk/SelectionActions"
import { Button } from "@/components/ui/button"
import { useAccess } from "@/hooks/use-can"
import { EntrySelectionContext, useListActions } from "@/hooks/use-entry-selection"
import type { EntryType, ListActionEntry } from "@/slots/slot-manager"
import { MAX_BULK_ENTRIES, type BulkResult } from "@/utils/api/bulk"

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
 */
export function EntrySelection({ entries, matching, children }: { entries: ListActionEntry[]; matching?: ReadonlySet<string>; children: ReactNode }) {
  const { t } = useTranslation()
  const can = useAccess()
  const moduleActions = useListActions()
  const [active, setActive] = useState(false)
  const [chosen, setChosen] = useState<ReadonlySet<string>>(new Set())
  const [running, setRunning] = useState<string | null>(null)
  const [result, setResult] = useState<BulkResult | null>(null)
  // Where a click with the shift key begins.
  const last = useRef<string | null>(null)

  const coreActions = bulkActions.filter(({ action = "edit" }) => can(action))
  const types = new Set([...coreActions, ...moduleActions].flatMap(({ entryTypes }) => entryTypes))
  const selectable = entries.filter(({ type }) => types.has(type))
  const selected = selectable.filter(({ uuid }) => chosen.has(uuid))
  const onlyPlaces = selectable.every(({ type }) => PLACES.includes(type))
  const notYetSelected = selectable.filter(({ uuid, type }) =>
    !chosen.has(uuid) && (!matching || matching.has(uuid)) && (onlyPlaces || !PLACES.includes(type)))

  function problemOf(entryTypes: EntryType[], max = Infinity) {
    const wrong = [...new Set(selected.map(({ type }) => type))].filter((type) => !entryTypes.includes(type))
    if (wrong.length > 0) return t("inventory.selection.notFor", { types: wrong.map((type) => t(`inventory.selection.types.${type}`)).join(", ") })
    return selected.length > max ? t("inventory.selection.tooMany", { max }) : ""
  }
  const actions: SelectionAction[] = [
    ...coreActions.map(({ id, labelKey, icon, entryTypes, primary = false }) => ({
      key: id, label: t(labelKey), icon, primary, problem: problemOf(entryTypes, MAX_BULK_ENTRIES), run: () => setRunning(id),
    })),
    ...moduleActions.map(({ module, id, labelKey, icon, entryTypes }) => ({
      key: `${module}:${id}`, label: t(labelKey), icon, primary: false, problem: problemOf(entryTypes), run: () => setRunning(`${module}:${id}`),
    })),
  ]
  // The buttons have no room for it, the menu shows it with the action.
  const problems = actions.filter(({ primary, problem }) => primary && problem)
  const CoreAction = coreActions.find(({ id }) => id === running)?.component
  const ModuleAction = moduleActions.find(({ module, id }) => `${module}:${id}` === running)?.component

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

  function finish(done: boolean, changes?: BulkResult) {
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
      {!active && <Button type="button" variant="outline" size="sm" className="mb-4" onClick={() => setActive(true)}>
        <ListChecks />{t("inventory.selection.start")}
      </Button>}
      {children}
      {active && <>
        {/* Keeps the last cards clear of the bar. */}
        <div className="h-28" aria-hidden="true" />
        <div data-entry-selection role="toolbar" aria-label={t("inventory.selection.label")} className="fixed inset-x-3 bottom-3 z-40 mx-auto grid max-w-3xl gap-2 rounded-xl border bg-popover p-3 shadow-lg">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1">
              <Button type="button" variant="ghost" size="icon-sm" aria-label={t("inventory.selection.stop")} title={t("inventory.selection.stop")} onClick={stop}><X /></Button>
              <p role="status" className="text-sm font-medium">{t("inventory.selection.count", { count: selected.length })}</p>
            </div>
            <div className="ml-auto flex flex-wrap items-center justify-end gap-2">
              <Button type="button" variant="ghost" size="sm" disabled={notYetSelected.length === 0} onClick={() => { setResult(null); setChosen(new Set([...selected, ...notYetSelected].map(({ uuid }) => uuid))) }}>
                {t("inventory.selection.all")}
              </Button>
              <SelectionActions actions={actions} disabled={selected.length === 0} />
            </div>
          </div>
          {result && <p aria-live="polite" className="text-sm text-muted-foreground">
            {t("bulk.changed", { count: result.changed })}{result.unchanged > 0 && ` ${t("bulk.unchanged", { count: result.unchanged })}`}
          </p>}
          {problems.map(({ key, label, problem }) => <p key={key} className="text-xs text-muted-foreground max-md:hidden">{label}: {problem}</p>)}
        </div>
      </>}
      {CoreAction && <CoreAction entries={selected} onClose={finish} onDeselect={deselect} />}
      {ModuleAction && <ModuleAction entries={selected} onClose={(done) => finish(done)} />}
    </EntrySelectionContext>
  )
}
