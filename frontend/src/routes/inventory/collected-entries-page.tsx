import { useEffect, useRef, useState, type MouseEvent } from "react"
import { Archive, Box, DoorOpen, Package, ScanLine, X } from "lucide-react"
import { useTranslation } from "react-i18next"
import { useLocation, useNavigate } from "react-router"

import { askConfirm } from "@/components/confirm/confirm"
import { SelectionCheckbox } from "@/components/bulk/SelectionCheckbox"
import { EntrySelection } from "@/components/inventory/shared/EntrySelection"
import ScanMatchesModal from "@/components/inventory/codes/ScanMatchesModal"
import { BarcodeInputForm } from "@/components/qr-bar-code/BarcodeInputForm"
import Scanner from "@/components/qr-bar-code/Scanner"
import { Button } from "@/components/ui/button"
import { useCardSelection } from "@/hooks/use-entry-selection"
import { useIsMobile } from "@/hooks/use-mobile"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import BaseScreen from "@/layouts/BaseScreen"
import type { EntryType } from "@/slots/slot-manager"
import { MAX_BULK_ENTRIES } from "@/utils/api/bulk"
import { inventoryApi, type CodeLookupMatch } from "@/utils/api/inventory"
import { loadCollected, storeCollected, type CollectedEntry, type CollectRequest } from "@/utils/collected-entries"
import { lookupScannedCode } from "@/utils/scan-code"

const ICONS = { area: DoorOpen, shelf: Archive, box: Box, article: Package }
// So many IDs fit into an address.
const CHUNK = 80

/** Which of the entries still are in the inventory, with their present names. */
async function reloadEntries(entries: CollectedEntry[]) {
  const chunks = Array.from({ length: Math.ceil(entries.length / CHUNK) }, (_, index) => entries.slice(index * CHUNK, (index + 1) * CHUNK))
  const found = await Promise.all(chunks.map((chunk) => inventoryApi.listEntries({ ids: chunk.map(({ uuid }) => uuid) })))
  return new Map(found.flat().map(({ uuid, name, type }) => [uuid, { uuid, name, type }]))
}

/** Scan one thing after another, then do something with all of them. */
export default function CollectedEntriesPage() {
  const { t } = useTranslation()
  const { selectedInventoryUuid } = useSelectedInventory()
  return (
    <BaseScreen title={t("collected.title")} description={t("collected.description")} back={{ to: "/app/codemanagement", label: t("manageCodes.title") }}>
      {selectedInventoryUuid ? <CollectedEntries key={selectedInventoryUuid} inventory={selectedInventoryUuid} />
        : <p className="text-sm text-muted-foreground">{t("search.noInventory")}</p>}
    </BaseScreen>
  )
}

function CollectedEntries({ inventory }: { inventory: string }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const isMobile = useIsMobile()
  const request = useLocation().state as CollectRequest | null
  const [entries, setEntries] = useState(() => {
    const stored = loadCollected(inventory)
    const known = new Set(stored.map(({ uuid }) => uuid))
    return [...(request?.collect.filter(({ uuid }) => !known.has(uuid)) ?? []), ...stored]
  })
  // Whoever comes with a selection goes on with it. What was left on the list from before stays there unselected.
  const [preselected, setPreselected] = useState<ReadonlySet<string>>(() => new Set((request?.collect ?? entries).map(({ uuid }) => uuid)))
  const [cameraOpen, setCameraOpen] = useState(false)
  const [notice, setNotice] = useState("")
  const [question, setQuestion] = useState<{ matches: CodeLookupMatch[]; answer: (match: CodeLookupMatch | null) => void } | null>(null)
  // The next code of the queue can come before the page is drawn again, so it reads the list from here.
  const latest = useRef(entries)
  const form = useRef<HTMLDivElement>(null)

  function change(next: CollectedEntry[]) {
    latest.current = next
    storeCollected(inventory, next)
    setEntries(next)
  }

  useEffect(() => {
    storeCollected(inventory, latest.current)
    // Loading the page again must not bring back what was taken off the list.
    if (request) void navigate(".", { replace: true, state: null })
  }, [inventory, navigate, request])

  useEffect(() => {
    let active = true
    const reload = () => {
      const asked = latest.current
      if (asked.length === 0) return
      // Without an answer the list stays as it is. An action still says which entries are gone.
      reloadEntries(asked).then((found) => {
        if (!active) return
        const ids = new Set(asked.map(({ uuid }) => uuid))
        const next = latest.current.flatMap((entry) => ids.has(entry.uuid) ? found.get(entry.uuid) ?? [] : entry)
        latest.current = next
        storeCollected(inventory, next)
        setEntries(next)
      }, () => undefined)
    }
    reload()
    window.addEventListener("openinvento:inventory-moved", reload)
    return () => { active = false; window.removeEventListener("openinvento:inventory-moved", reload) }
  }, [inventory])

  async function handleCode(code: string) {
    setNotice("")
    const { matches } = await lookupScannedCode(code.trim(), inventory)
    const here = matches.filter((match) => match.inventory.uuid === inventory && match.type in ICONS)
    if (here.length === 0) throw new Error(t("collected.otherInventory", { name: matches[0].name, inventory: matches[0].inventory.name }))
    // Several pieces with the same number are still one entry.
    const different = [...new Map(here.map((match) => [match.uuid, match])).values()]
    const match = different.length === 1 ? different[0] : await new Promise<CodeLookupMatch | null>((resolve) => setQuestion({
      matches: different, answer: (chosen) => { setQuestion(null); resolve(chosen) },
    }))
    if (!match) return
    const { uuid, name } = match
    if (latest.current.some((entry) => entry.uuid === uuid)) {
      setPreselected((current) => new Set([...current, uuid]))
      setNotice(t("collected.already", { name }))
      return
    }
    if (latest.current.length >= MAX_BULK_ENTRIES) throw new Error(t("collected.full", { max: MAX_BULK_ENTRIES }))
    change([{ uuid, name, type: match.type as EntryType }, ...latest.current])
    setPreselected((current) => new Set([...current, uuid]))
    setNotice(t("collected.added", { name }))
    // Not in Safari.
    navigator.vibrate?.(60)
  }

  async function clear() {
    // A single entry goes as with the button of its row, without a question.
    if (latest.current.length > 1 && !await askConfirm({
      title: t("collected.clearQuestion.title"),
      text: t("collected.clearQuestion.text", { count: latest.current.length }),
      action: t("collected.clear"),
      destructive: true,
    })) return
    change([])
    setNotice("")
  }

  /** A barcode scanner types into what has the focus, so a click in the list gives it back to the field. */
  function focusField(event: MouseEvent) {
    if (event.detail > 0 && !isMobile) form.current?.querySelector("input")?.focus()
  }

  return (
    <div className="grid gap-6">
      {cameraOpen ? <Scanner continuous waiting={question !== null} onClose={() => setCameraOpen(false)} onCodeDetected={handleCode} /> : (
        <div className="grid gap-4 md:grid-cols-[auto_minmax(0,1fr)] md:items-end">
          <Button type="button" className="py-6" onClick={() => { setNotice(""); setCameraOpen(true) }}><ScanLine />{t("collected.camera")}</Button>
          <div ref={form}>
            <BarcodeInputForm onSubmit={handleCode} autoFocus={!isMobile} label={t("collected.code")} placeholder={t("collected.codePlaceholder")} submitLabel={t("collected.add")} />
          </div>
        </div>
      )}
      <p role="status" className="min-h-5 text-sm font-medium wrap-anywhere">{notice}</p>
      <div onClick={focusField}>
        <EntrySelection entries={entries} places preselected={preselected} without="scan">
          {entries.length === 0 ? (
            <div className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("collected.empty")}</div>
          ) : (
            <>
              <ul className="overflow-hidden rounded-xl border bg-card">
                {entries.map((entry) => <CollectedRow key={entry.uuid} entry={entry} onRemove={() => change(entries.filter(({ uuid }) => uuid !== entry.uuid))} />)}
              </ul>
              <Button type="button" variant="ghost" size="sm" className="mt-3" onClick={() => void clear()}><X />{t("collected.clear")}</Button>
            </>
          )}
        </EntrySelection>
      </div>
      {question && <ScanMatchesModal matches={question.matches} onClose={() => question.answer(null)} onSelect={async (match) => question.answer(match)} />}
    </div>
  )
}

function CollectedRow({ entry, onRemove }: { entry: CollectedEntry; onRemove: () => void }) {
  const { t } = useTranslation()
  const selection = useCardSelection(entry.uuid, entry.type)
  const Icon = ICONS[entry.type]
  return (
    <li className={`flex items-center gap-3 border-b p-3 last:border-b-0 ${selection ? "cursor-pointer" : ""} ${selection?.selected ? "bg-primary/10" : ""}`} onClick={selection ? (event) => selection.toggle(event.shiftKey) : undefined}
      onMouseDown={(event) => { if (event.shiftKey) event.preventDefault() }}>
      {selection && <SelectionCheckbox selection={selection} name={entry.name} />}
      <Icon className="size-5 shrink-0 text-primary" />
      <span className="min-w-0 flex-1">
        <span className="block truncate font-medium">{entry.name}</span>
        <span className="block text-sm text-muted-foreground">{t(`search.types.${entry.type}`)}</span>
      </span>
      <Button type="button" variant="ghost" size="icon-sm" aria-label={t("collected.remove", { name: entry.name })} onClick={(event) => { event.stopPropagation(); onRemove() }}><X /></Button>
    </li>
  )
}
