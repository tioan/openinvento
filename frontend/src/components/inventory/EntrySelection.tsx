import { useMemo, useState, type ReactNode } from "react"
import { useTranslation } from "react-i18next"
import { ListChecks, X } from "lucide-react"

import { Button } from "@/components/ui/button"
import { EntrySelectionContext, useListActions } from "@/hooks/use-entry-selection"
import type { EntryType, ListActionEntry } from "@/slots/slot-manager"

/**
 * Lets people select entries in the list inside, for the actions that modules register. Without such an action it
 * only shows the list.
 *
 * `entries` are the ones whose cards are shown at the moment. An action never gets one that somebody can't see,
 * for example because of a filter that was set afterwards.
 *
 * `matching` has the IDs of those that "Select all" takes. With a filter, a list also shows boxes that don't match, as
 * the place of an entry that does. They can only be selected one by one.
 */
export function EntrySelection({ entries, matching, children }: { entries: ListActionEntry[]; matching?: ReadonlySet<string>; children: ReactNode }) {
  const { t } = useTranslation()
  const actions = useListActions()
  const [active, setActive] = useState(false)
  const [chosen, setChosen] = useState<ReadonlySet<string>>(new Set())
  const [running, setRunning] = useState<string | null>(null)

  const types = new Set(actions.flatMap(({ entryTypes }) => entryTypes))
  const selectable = entries.filter(({ type }) => types.has(type))
  const selected = selectable.filter(({ uuid }) => chosen.has(uuid))
  const notYetSelected = selectable.filter(({ uuid }) => !chosen.has(uuid) && (!matching || matching.has(uuid)))
  const action = actions.find(({ module, id }) => `${module}:${id}` === running)

  const typeKey = [...types].sort().join()
  const context = useMemo(() => active ? {
    canSelect: (type: EntryType) => typeKey.split(",").includes(type),
    isSelected: (uuid: string) => chosen.has(uuid),
    toggle: (uuid: string) => setChosen((current) => {
      const next = new Set(current)
      if (!next.delete(uuid)) next.add(uuid)
      return next
    }),
  } : null, [active, chosen, typeKey])

  function stop() {
    setActive(false)
    setChosen(new Set())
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
        <div data-entry-selection role="toolbar" aria-label={t("inventory.selection.label")} className="fixed inset-x-3 bottom-3 z-40 mx-auto flex max-w-3xl flex-wrap items-center justify-between gap-2 rounded-xl border bg-popover p-3 shadow-lg">
          <div className="flex items-center gap-1">
            <Button type="button" variant="ghost" size="icon-sm" aria-label={t("inventory.selection.stop")} title={t("inventory.selection.stop")} onClick={stop}><X /></Button>
            <p role="status" className="text-sm font-medium">{t("inventory.selection.count", { count: selected.length })}</p>
          </div>
          <div className="ml-auto flex flex-wrap items-center justify-end gap-2">
            <Button type="button" variant="ghost" size="sm" disabled={notYetSelected.length === 0} onClick={() => setChosen(new Set([...selected, ...notYetSelected].map(({ uuid }) => uuid)))}>
              {t("inventory.selection.all")}
            </Button>
            {actions.map(({ module, id, labelKey, icon: Icon, entryTypes }) => (
              <Button
                key={`${module}:${id}`}
                type="button"
                size="sm"
                disabled={selected.length === 0 || selected.some(({ type }) => !entryTypes.includes(type))}
                onClick={() => setRunning(`${module}:${id}`)}
              >
                <Icon />{t(labelKey)}
              </Button>
            ))}
          </div>
        </div>
      </>}
      {action && <action.component
        entries={selected}
        onClose={(done) => {
          setRunning(null)
          if (done) stop()
        }}
      />}
    </EntrySelectionContext>
  )
}
