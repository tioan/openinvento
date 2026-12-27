import { useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { ArrowRight } from "lucide-react"
import { useTranslation } from "react-i18next"

import { StatusNotice } from "@/components/inventory/entry-status"
import { Button } from "@/components/ui/button"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import Slot from "@/slots/Slot"
import type { ScanActionResult } from "@/slots/slot-manager"
import { inventoryApi, type CodeLookupMatch } from "@/utils/api/inventory"
import { EntryActions } from "./EntryActions"
import type { ActionOutcome } from "./use-entry-actions"

type ScanActionSheetProps = {
  entry: CodeLookupMatch
  otherInventory: boolean
  /** Whether the next action stays for the codes after it. */
  keep: boolean
  onStock: (change: number, back?: string[]) => Promise<ActionOutcome>
  onMove: () => void
  onPutIn: () => void
  onOpen: () => Promise<void>
  onModuleDone: (result: ScanActionResult) => void
  onClose: () => void
  /** Dialogs that open on top of the sheet. Next to it, a click into them would close it. */
  children?: ReactNode
}

type Details = NonNullable<Awaited<ReturnType<typeof inventoryApi.getEntryWithPlaces>>>

/** Asks what to do with a scanned entry. */
export function ScanActionSheet({ entry, otherInventory, keep, onStock, onMove, onPutIn, onOpen, onModuleDone, onClose, children }: ScanActionSheetProps) {
  const { t } = useTranslation()
  const titleRef = useRef<HTMLHeadingElement>(null)
  const [details, setDetails] = useState<Details | null>(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  // What was archived has only one action, until it is active again.
  const [reloads, setReloads] = useState(0)
  const [isBack, setIsBack] = useState(false)
  const isArchived = entry.archived && !isBack
  const shown = useMemo(() => isBack ? { ...entry, status: "active" as const, status_on: null, archived: false } : entry, [entry, isBack])

  useEffect(() => {
    let active = true
    // Without the details, the name and the actions are still there.
    inventoryApi.getEntryWithPlaces(entry).catch(() => null).then((loaded) => {
      if (!active) return
      setDetails(loaded)
      setLoading(false)
    })
    return () => { active = false }
  }, [entry, reloads])

  async function run(action: () => Promise<ActionOutcome | void>) {
    setBusy(true)
    setError("")
    try {
      const outcome = await action()
      if (typeof outcome === "object") setError(outcome.error)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("scanActions.errors.failed"))
    } finally {
      setBusy(false)
    }
  }

  const description = [
    t(`manageCodes.types.${entry.type}`, { defaultValue: entry.type }),
    otherInventory && entry.inventory.name,
    details?.places.join(" › "),
    entry.type === "article" && details && t("areas.detail.inStock", { count: details.entry.quantity }),
  ].filter(Boolean).join(" · ")

  return (
    <Sheet open onOpenChange={(open) => { if (!open) onClose() }}>
      {/* The title gets the focus: a barcode scanner types into what has it, and its Enter would press a button. */}
      <SheetContent side="bottom" initialFocus={titleRef} className="mx-auto max-h-[90dvh] w-full gap-0 overflow-y-auto rounded-t-2xl pb-[max(1rem,env(safe-area-inset-bottom))] sm:max-w-md">
        <SheetHeader className="pr-12">
          <SheetTitle ref={titleRef} tabIndex={-1} className="text-lg wrap-anywhere outline-none">{entry.name}</SheetTitle>
          <SheetDescription className="wrap-anywhere">{description}</SheetDescription>
          {entry.serial_number && (
            <p className="text-sm wrap-anywhere text-muted-foreground">
              {t("search.serialNumbers", { numbers: entry.serial_number.serial_number })}
              {entry.serial_number.gone && ` (${t("articles.pieces.noLongerInStock")})`}
            </p>
          )}
        </SheetHeader>
        <div className="grid gap-3 px-4">
          {error && <p role="alert" className="rounded-lg bg-destructive/10 p-3 text-sm wrap-anywhere text-destructive">{error}</p>}
          {!loading && <StatusNotice
            entry={isBack ? shown : details?.entry ?? shown} readOnly={otherInventory}
            onChanged={() => { setIsBack(true); setReloads((number) => number + 1) }}
          />}
          {isArchived ? <Button type="button" className="h-11" variant="ghost" disabled={busy} onClick={() => void run(onOpen)}>
            {t("scanActions.open")} <ArrowRight />
          </Button> : <EntryActions
            // The order depends on the details, and a button must not move away under a finger.
            key={loading ? "loading" : "ready"}
            entry={shown}
            stockTracking={details?.entry.stock_tracking ?? false}
            busy={busy || loading}
            onStock={(change, back) => void run(() => onStock(change, back))}
            onMove={onMove}
            onPutIn={onPutIn}
            onOpen={() => void run(onOpen)}
          >
            {!loading && <Slot name="scan-actions" entry={shown} busy={busy} keep={keep} onDone={onModuleDone} />}
          </EntryActions>}
        </div>
        {children}
      </SheetContent>
    </Sheet>
  )
}
