import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react"
import { Archive, ArrowRight, Box as BoxIcon, DoorOpen, LoaderCircle, MapPin, Package, ScanLine } from "lucide-react"
import { useTranslation } from "react-i18next"
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router"

import { AreaDialog } from "@/components/inventory/locations/area-dialog"
import { EntryListFilter } from "@/components/inventory/shared/EntryListFilter"
import { InventoryModal } from "@/components/inventory/shared/inventory-modal"
import { NewContainerDialog } from "@/components/inventory/locations/new-container-dialog"
import type { NewLabel } from "@/components/inventory/codes/new-label-notice"
import { Button } from "@/components/ui/button"
import { useAccess } from "@/hooks/use-can"
import { useEntryListFilter } from "@/hooks/use-entry-list-filter"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import BaseScreen from "@/layouts/BaseScreen"
import { inventoryApi, setSelectedInventory, type Area, type CodeLookupMatch, type InventoryEntry } from "@/utils/api/inventory"
import { entryPagePath } from "@/utils/entry-path"
import {
  assignedState, assignLabelPath, labelErrorMessage, locationIn, newArticlePath, readSeries, type AssignedState,
} from "@/utils/label-assignment"
import { formatLabelCode } from "@/utils/label-code"
import { fitsInto, scanErrorMessage, type ScannedState, type ScanRequest } from "@/utils/scan-actions"
import { getNotFoundReason, openInventoryOfEntry, type FreeLabel } from "@/utils/scan-code"

type EntryType = InventoryEntry["type"]
// With area, shelf and box, which listEntries adds.
type ListedEntry = Awaited<ReturnType<typeof inventoryApi.listEntries>>[number]

const ICONS = { article: Package, box: BoxIcon, shelf: Archive, area: DoorOpen }
const TYPES: EntryType[] = ["article", "box", "shelf", "area"]
// How many entries are added to the list at once.
const STEP = 50

/** Asks what a label that was printed in advance is on, and says so once it is known. */
export default function AssignLabelPage() {
  const { code = "" } = useParams()
  const assigned = (useLocation().state as Partial<AssignedState> | null)?.assigned
  return assigned ? <AssignedLabel key={code} code={code} entry={assigned} /> : <ScannedLabel key={code} code={code} />
}

function Loading() {
  const { t } = useTranslation()
  return <div role="status" aria-label={t("scanCode.loading")} className="flex justify-center p-8"><LoaderCircle className="size-6 animate-spin" /></div>
}

/** Looks the code up, because the page can be opened by its address. A label that has an entry leads to it. */
function ScannedLabel({ code }: { code: string }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const { external } = readSeries(params)
  const [label, setLabel] = useState<FreeLabel | "unknown" | null>(null)
  const [error, setError] = useState("")

  useEffect(() => {
    let active = true
    void (async () => {
      try {
        const { matches: [match] } = await inventoryApi.lookupLabelCode(code)
        if (!active) return
        const target = match ? await openInventoryOfEntry(match) : null
        if (!active) return
        if (!target) setLabel("unknown")
        // The mounted layout only loads the selected inventory on load, like the inventory switcher.
        else if (target.inventoryChanged) window.location.replace(target.path)
        else navigate(target.path, { replace: true, state: { scanned: match } satisfies ScannedState })
      } catch (reason) {
        if (!active) return
        const notFound = getNotFoundReason(reason)
        if (notFound?.kind === "label_unassigned") setLabel(notFound)
        else if (notFound) setLabel("unknown")
        else setError(reason instanceof Error ? reason.message : t("scanner.errors.lookup"))
      }
    })()
    return () => { active = false }
  }, [code, navigate, t])

  if (label && label !== "unknown") return <FreeLabelInInventory label={label} />
  if (!label && !error) return <Loading />
  return (
    <BaseScreen title={t("scanCode.notFoundTitle")} back={{ to: "/app/codemanagement", label: t("manageCodes.title") }}>
      <p role={error ? "alert" : undefined} className="mb-6 text-sm text-muted-foreground">{error || t("scanCode.notFoundDescription")}</p>
      <ScanNext request={{ next: true, external }} />
    </BaseScreen>
  )
}

/** Selects the inventory of the label first: the lists and forms only know the selected one. */
function FreeLabelInInventory({ label }: { label: FreeLabel }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const can = useAccess()
  const { inventories, selectedInventoryUuid } = useSelectedInventory()
  const { uuid, name } = label.inventory
  const own = inventories.find((inventory) => inventory.uuid === uuid)
  const elsewhere = own !== undefined && selectedInventoryUuid !== uuid
  // Whether its inventory was selected already. Then somebody has chosen another one since, maybe in another tab.
  const [arrived, setArrived] = useState(false)
  if (own && !elsewhere && !arrived) setArrived(true)

  const select = useCallback(() => {
    setSelectedInventory(uuid)
    // Like the inventory switcher. The address keeps what the page needs.
    void navigate(0)
  }, [navigate, uuid])

  // Only on arrival. Otherwise two tabs with labels of two inventories would reload each other for ever.
  useEffect(() => {
    if (elsewhere && !arrived) select()
  }, [arrived, elsewhere, select])

  // The role comes with the inventories.
  if (inventories.length === 0 || (elsewhere && !arrived)) return <Loading />
  if (elsewhere) return (
    <BaseScreen title={t("assignLabel.title")} back={{ to: "/app/codemanagement", label: t("manageCodes.title") }}>
      <p className="mb-6 text-sm wrap-anywhere">{t("assignLabel.otherInventory", { inventory: name })}</p>
      <Button type="button" className="h-auto min-h-11 whitespace-normal" onClick={select}>{t("assignLabel.switchInventory", { inventory: name })}</Button>
    </BaseScreen>
  )
  const shown = formatLabelCode(label.code, own?.label_code_grouping)
  const canEdit = can("edit", uuid)
  return (
    <BaseScreen title={t("assignLabel.title")} description={t("assignLabel.description", { code: shown, inventory: name })} back={{ to: "/app/codemanagement", label: t("manageCodes.title") }}>
      <div data-free-label={label.code}>
        {canEdit ? <LabelAssignment label={label} shown={shown} /> : <p className="text-sm">{t("assignLabel.refused")}</p>}
      </div>
    </BaseScreen>
  )
}

function LabelAssignment({ label, shown }: { label: FreeLabel; shown: string }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const series = readSeries(params)
  const [entries, setEntries] = useState<ListedEntry[] | null>(null)
  const [error, setError] = useState("")
  const [creating, setCreating] = useState<Exclude<EntryType, "article"> | null>(null)
  const [withLabel, setWithLabel] = useState(true)
  const [chosen, setChosen] = useState<InventoryEntry | null>(null)

  useEffect(() => {
    let active = true
    inventoryApi.listEntries().then(
      (loaded) => { if (active) setEntries(loaded) },
      (reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : t("manageCodes.errors.load")) },
    )
    return () => { active = false }
  }, [t])

  if (error) return (
    <div className="grid justify-items-start gap-4">
      <p role="alert" className="w-full rounded-lg bg-destructive/10 p-3 text-sm text-destructive">{error}</p>
      <ScanNext request={{ next: true, external: series.external }} />
    </div>
  )
  if (!entries) return <Loading />

  const areas = entries.filter(({ type }) => type === "area") as Area[]
  const byId = new Map<string, InventoryEntry>(entries.map((entry) => [entry.uuid, entry]))
  const place = entries.find(({ uuid, type }) => uuid === series.place && type !== "article") ?? null
  const types = TYPES.filter((type) => !place || fitsInto(type, place.type))
  const newLabel: NewLabel | undefined = withLabel ? { code: label.code, shown, onDrop: () => setWithLabel(false) } : undefined

  function create(type: Exclude<EntryType, "article">) {
    setWithLabel(true)
    setCreating(type)
  }

  function finish(entry: AssignedState["assigned"]) {
    void navigate(assignLabelPath(label.code, series), { replace: true, state: assignedState(entry) })
  }

  function finishNew(entry: AssignedState["assigned"]) {
    if (withLabel) finish(entry)
    else void navigate(entryPagePath(entry.type, entry.uuid))
  }

  function forgetPlace() {
    setParams((current) => {
      const next = new URLSearchParams(current)
      next.delete("place")
      return next
    }, { replace: true })
  }

  return (
    <div className="grid gap-6">
      <p className="text-sm">{t("assignLabel.hint")}</p>
      <section aria-labelledby="assign-label-new" className="grid gap-4 rounded-xl border bg-card p-4">
        <h2 id="assign-label-new" className="font-semibold">{t("assignLabel.newEntry")}</h2>
        {series.place && (
          <div className="flex items-center gap-2 text-sm" data-place={place?.uuid}>
            <MapPin className="size-4 shrink-0 text-primary" />
            <p className="min-w-0 flex-1 wrap-anywhere">{place ? t("assignLabel.goesInto", { place: place.name }) : t("assignLabel.placeGone")}</p>
            {place && <Button type="button" variant="outline" size="sm" onClick={forgetPlace}>{t("assignLabel.otherPlace")}</Button>}
          </div>
        )}
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {types.map((type) => {
            const Icon = ICONS[type]
            const text = <><Icon /> {t(`assignLabel.new.${type}`)}</>
            return type === "article" ? (
              <Button key={type} className="h-auto min-h-11 whitespace-normal" nativeButton={false} render={<Link to={newArticlePath(label.code, place, place ? series : { external: series.external })} />}>{text}</Button>
            ) : (
              <Button key={type} type="button" variant="outline" className="h-auto min-h-11 whitespace-normal" onClick={() => create(type)}>{text}</Button>
            )
          })}
        </div>
      </section>
      <section aria-labelledby="assign-label-existing" className="rounded-xl border bg-card p-4">
        <h2 id="assign-label-existing" className="font-semibold">{t("assignLabel.existing")}</h2>
        <p className="mb-4 text-sm text-muted-foreground">{t("assignLabel.existingHint")}</p>
        <EntryChoice entries={entries} onChoose={setChosen} />
      </section>

      {creating === "area" && (
        <AreaDialog target={{ parent: place?.uuid }} areas={areas} label={newLabel} onClose={() => setCreating(null)} onSaved={finishNew} />
      )}
      {(creating === "shelf" || creating === "box") && (
        <NewContainerDialog
          type={creating}
          inventory={label.inventory.uuid}
          areas={areas}
          start={place ? locationIn(place) : { area: "", shelf: null, parent_box: null }}
          label={newLabel}
          onClose={() => setCreating(null)}
          onCreated={finishNew}
        />
      )}
      {chosen && <ConfirmDialog code={label.code} shown={shown} entry={chosen} place={canGoInto(chosen, place, byId) ? place : null} onClose={() => setChosen(null)} onAssigned={() => finish(chosen)} />}
    </div>
  )
}

/** The places around an entry, from the outermost to the one it is in. */
function placesOf(entry: InventoryEntry, byId: Map<string, InventoryEntry>) {
  const places: InventoryEntry[] = []
  let place = byId.get(entry.parent ?? "")
  while (place && !places.includes(place)) {
    places.unshift(place)
    place = byId.get(place.parent ?? "")
  }
  return places
}

/** Whether an entry can be put into a place that it isn't in yet. */
const canGoInto = (entry: InventoryEntry, place: InventoryEntry | null, byId: Map<string, InventoryEntry>) =>
  place !== null && entry.parent !== place.uuid && fitsInto(entry.type, place.type)
  && ![...placesOf(place, byId), place].some(({ uuid }) => uuid === entry.uuid)

/** The entries without a label, to choose one from. */
function EntryChoice({ entries, onChoose }: { entries: ListedEntry[]; onChoose: (entry: InventoryEntry) => void }) {
  const { t } = useTranslation()
  const free = entries.filter(({ label_code }) => !label_code)
  const listFilter = useEntryListFilter(free)
  const [limit, setLimit] = useState(STEP)
  const byId = new Map<string, InventoryEntry>(entries.map((entry) => [entry.uuid, entry]))
  const found = free.filter(({ uuid }) => listFilter.found.has(uuid))

  return (
    <>
      <EntryListFilter state={listFilter} />
      {found.length === 0 ? (
        <p className="rounded-xl border border-dashed p-6 text-center text-sm text-muted-foreground">{t(free.length === 0 ? "assignLabel.noneLeft" : "search.empty")}</p>
      ) : (
        <ul className="divide-y overflow-hidden rounded-lg border">
          {found.slice(0, limit).map((entry) => {
            const Icon = ICONS[entry.type]
            const places = placesOf(entry, byId).map(({ name }) => name).join(" / ")
            return (
              <li key={entry.uuid}>
                <button type="button" data-entry={entry.uuid} className="flex min-h-14 w-full items-center gap-3 p-3 text-left transition-colors hover:bg-muted/50" onClick={() => onChoose(entry)}>
                  <Icon className="size-5 shrink-0 text-primary" />
                  <span className="min-w-0 flex-1 wrap-anywhere">
                    <span className="block font-medium">{entry.name}</span>
                    <span className="block text-xs text-muted-foreground">{t(`search.types.${entry.type}`)}{places && ` · ${places}`}</span>
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      )}
      {found.length > limit && (
        <Button type="button" variant="outline" className="mt-3 w-full" onClick={() => setLimit(limit + STEP)}>{t("assignLabel.more", { count: found.length - limit })}</Button>
      )}
    </>
  )
}

function ConfirmDialog({ code, shown, entry, place, onClose, onAssigned }: {
  code: string
  shown: string
  entry: InventoryEntry
  // Where everything goes, if the entry can go there and isn't there yet.
  place: InventoryEntry | null
  onClose: () => void
  onAssigned: () => void
}) {
  const { t } = useTranslation()
  const [move, setMove] = useState(true)
  const [saving, setSaving] = useState(false)
  // Moving comes second and can fail alone.
  const [assigned, setAssigned] = useState(false)
  const [error, setError] = useState("")

  async function assign(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSaving(true)
    setError("")
    try {
      // Once more after an error changes nothing.
      await inventoryApi.assignLabel(code, entry.uuid)
    } catch (reason) {
      setError(labelErrorMessage(t, reason, t("scanActions.errors.failed")))
      setSaving(false)
      return
    }
    setAssigned(true)
    try {
      if (place && move) await inventoryApi.moveEntry(entry.uuid, { parent: place.uuid })
      onAssigned()
    } catch (reason) {
      setError(t("assignLabel.notMoved", { reason: scanErrorMessage(t, reason) }))
      setSaving(false)
    }
  }

  return (
    <InventoryModal title={t("assignLabel.confirmTitle")} open submitting={saving} submitLabel={t(assigned ? "labelBatches.tryAgain" : "assignLabel.assign")} onClose={assigned ? onAssigned : onClose} onSubmit={assign}>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <p className="text-sm wrap-anywhere">{t("assignLabel.confirm", { code: shown, name: entry.name })}</p>
      {place && (
        <label className="flex min-h-11 items-center gap-3 text-sm">
          <input type="checkbox" name="move" className="size-4 shrink-0" checked={move} onChange={(event) => setMove(event.target.checked)} />
          <span className="min-w-0 wrap-anywhere">{t("assignLabel.moveToo", { place: place.name })}</span>
        </label>
      )}
    </InventoryModal>
  )
}

/** The label has its entry. Goes on with the next label, or to the entry. */
function AssignedLabel({ code, entry }: { code: string; entry: AssignedState["assigned"] }) {
  const { t } = useTranslation()
  const [params] = useSearchParams()
  const { place: placeUuid, external } = readSeries(params)
  const { selectedInventory: inventory } = useSelectedInventory()
  const [place, setPlace] = useState<InventoryEntry | "gone" | "failed" | null>(null)
  // Without the place, a scan would go on with something else.
  const waiting = !inventory || (placeUuid !== undefined && (place === null || place === "failed"))

  useEffect(() => {
    if (!placeUuid || place !== null) return
    let active = true
    inventoryApi.getEntry<InventoryEntry>(placeUuid).then(
      (found) => { if (active) setPlace(found ?? "gone") },
      () => { if (active) setPlace("failed") },
    )
    return () => { active = false }
  }, [place, placeUuid])

  const target: CodeLookupMatch | null = place && typeof place === "object" && inventory ? {
    uuid: place.uuid, identifier: place.identifier, name: place.name, type: place.type,
    inventory: { uuid: inventory.uuid, name: inventory.name }, matched_by: "identifier",
  } : null
  return (
    <BaseScreen title={t("assignLabel.doneTitle")} back={{ to: "/app/codemanagement", label: t("manageCodes.title") }}>
      <div className="grid gap-4 sm:max-w-md" data-assigned-label={code}>
        <p role="status" className="wrap-anywhere">{t("assignLabel.done", { code: formatLabelCode(code, inventory?.label_code_grouping), name: entry.name })}</p>
        <ScanNext request={target ? { target, external } : { next: true, external }} disabled={waiting}>
          {target && <p className="text-sm wrap-anywhere text-muted-foreground">{t("assignLabel.nextGoesInto", { place: target.name })}</p>}
          {place === "gone" && <p className="text-sm text-muted-foreground">{t("assignLabel.placeGone")}</p>}
          {place === "failed" && (
            <div role="alert" className="grid justify-items-start gap-2 text-sm">
              <p>{t("assignLabel.placeFailed")}</p>
              <Button type="button" size="sm" variant="outline" onClick={() => setPlace(null)}>{t("labelBatches.tryAgain")}</Button>
            </div>
          )}
        </ScanNext>
        <Button className="h-11" variant="outline" nativeButton={false} render={<Link to={entryPagePath(entry.type, entry.uuid)} />}>
          {t("assignLabel.open")} <ArrowRight />
        </Button>
      </div>
    </BaseScreen>
  )
}

/** Opens the scanner again the way it was. */
function ScanNext({ request, disabled, children }: { request: ScanRequest; disabled?: boolean; children?: ReactNode }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  return (
    <>
      <Button type="button" className="h-11" disabled={disabled} onClick={() => void navigate("/app/codemanagement", { state: request })}>
        <ScanLine /> {t("assignLabel.next")}
      </Button>
      {children}
    </>
  )
}
