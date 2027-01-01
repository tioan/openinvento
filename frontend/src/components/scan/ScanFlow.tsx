import { useRef, useState, type MouseEvent } from "react"
import { X } from "lucide-react"
import { useTranslation } from "react-i18next"
import { useNavigate } from "react-router"

import ScanMatchesModal from "@/components/inventory/codes/ScanMatchesModal"
import ExternalBarcodeScannerModal from "@/components/qr-bar-code/ExternalBarcodeScannerModal"
import Scanner from "@/components/qr-bar-code/Scanner"
import { Button } from "@/components/ui/button"
import { Switch } from "@/components/ui/switch"
import { useAccess } from "@/hooks/use-can"
import { getSlotRegistrations, type KeptModuleAction, type ScanActionResult } from "@/slots/slot-manager"
import type { CodeLookupMatch } from "@/utils/api/inventory"
import { assignLabelPath } from "@/utils/label-assignment"
import { formatLabelCode } from "@/utils/label-code"
import { canMoveTo, isPlace, type KeptAction, type ScanRequest } from "@/utils/scan-actions"
import { getNotFoundReason, lookupScannedCode, type FreeLabel } from "@/utils/scan-code"
import { ActionResults } from "./ActionResults"
import { NewTargetDialog, type TargetChoice } from "./NewTargetDialog"
import { ScanActionSheet } from "./ScanActionSheet"
import { useEntryActions, type ActionOutcome } from "./use-entry-actions"

type ScanFlowProps = {
  /** The camera, or a barcode scanner that types like a keyboard. */
  input: "camera" | "external"
  selectedInventory: string | null
  request?: ScanRequest | null
  onOpen: (entry: CodeLookupMatch) => Promise<void>
  onClose: () => void
}

type Session = {
  /** This entry waits for its new place, which is the next code. */
  moving: CodeLookupMatch | null
  /** Whether the next action stays for the codes after it. */
  keep: boolean
  kept: KeptAction | null
}

type ModuleOutcome = ScanActionResult | "cancelled" | "unsuitable" | { error: string }

// What is asked at the moment. The next code waits for the answer.
type Question =
  | { kind: "matches"; matches: CodeLookupMatch[]; answer: (match: CodeLookupMatch | null) => void }
  | { kind: "actions"; entry: CodeLookupMatch; answer: () => void }
  | { kind: "module"; id: number; entry: CodeLookupMatch; action: KeptModuleAction; answer: (outcome: ModuleOutcome) => void }
  | { kind: "target"; scanned: CodeLookupMatch; target: CodeLookupMatch; answer: (choice: TargetChoice) => void }

function startSession(request?: ScanRequest | null): Session {
  if (request && "moving" in request) return { moving: request.moving, keep: false, kept: null }
  if (request && "target" in request) return { moving: null, keep: true, kept: { kind: "move", target: request.target } }
  return { moving: null, keep: false, kept: null }
}

/** Gives the focus back to the field after a click: the scanner types into what has it, and its Enter would click again. */
function focusField(event: MouseEvent<HTMLElement>) {
  // Not when a key was used for the click: whoever moves with the keyboard stays where they are.
  if (event.detail > 0) event.currentTarget.parentElement?.querySelector<HTMLInputElement>("form input")?.focus()
}

/**
 * Scans codes and does something with the entries behind them: one by one through a sheet that asks, or the same
 * for all of them. The kept action ends with the scanner and is never stored.
 */
export default function ScanFlow({ input: pageInput, selectedInventory, request, onOpen, onClose }: ScanFlowProps) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const can = useAccess()
  // Whoever comes back from assigning a label goes on with what they scanned it with.
  const input = request?.external ? "external" : pageInput
  const { results, changeStock, move, undo, reportDone, reportFailure, dialog } = useEntryActions()
  const [session, setSession] = useState(() => startSession(request))
  // The next code of the queue can come before the page is drawn again, so it reads the session from here.
  const latestSession = useRef(session)
  const [question, setQuestion] = useState<Question | null>(null)
  const nextRun = useRef(0)

  function update(changes: Partial<Session>) {
    latestSession.current = { ...latestSession.current, ...changes }
    setSession(latestSession.current)
  }

  function ask<T>(create: (answer: (value: T) => void) => Question) {
    return new Promise<T>((resolve) => setQuestion(create((value) => {
      setQuestion(null)
      resolve(value)
    })))
  }

  const chooseMatch = (matches: CodeLookupMatch[]) => matches.length === 1
    ? Promise.resolve(matches[0])
    : ask<CodeLookupMatch | null>((answer) => ({ kind: "matches", matches, answer }))

  /** Outside of the sheet, which shows errors itself, they go into the list. */
  function finish(outcome: ActionOutcome, name: string) {
    if (typeof outcome === "object") reportFailure(`${name}: ${outcome.error}`)
    // Not in Safari.
    else if (outcome === "done") navigator.vibrate?.(60)
  }

  function finishModule(result: ScanActionResult) {
    reportDone(result)
    finish("done", "")
  }

  async function moveToScanned(entry: CodeLookupMatch, matches: CodeLookupMatch[]) {
    const places = matches.filter((match) => canMoveTo(entry, match))
    if (places.length === 0) {
      const elsewhere = matches.every((match) => match.inventory.uuid !== entry.inventory.uuid)
      const noPlace = entry.type === "area" ? "scanActions.errors.noPlaceForArea" : "scanActions.errors.noPlace"
      throw new Error(t(elsewhere ? "scanActions.errors.otherInventory" : noPlace, { name: matches[0].name, entry: entry.name }))
    }
    const target = await chooseMatch(places)
    if (!target) return
    const outcome = await move(entry, target)
    // The scanner goes on waiting for a place that is allowed.
    if (typeof outcome === "object") throw new Error(outcome.error)
    finish(outcome, entry.name)
    update({ moving: null, ...(latestSession.current.keep && { kept: { kind: "move", target } }) })
  }

  /** Returns whether the kept action was meant for this entry. */
  async function runKept(kept: KeptAction, entry: CodeLookupMatch) {
    // Never by itself in another inventory: a product can be in several, and nobody looks at the screen.
    if (entry.inventory.uuid !== selectedInventory) return false
    if (kept.kind === "stock") {
      // Taking a piece that is gone already is a mistake that the sheet can explain.
      if (entry.type !== "article" || entry.serial_number?.gone) return false
      finish(await changeStock(entry, kept.change), entry.name)
      return true
    }
    if (kept.kind === "module") {
      const outcome = await ask<ModuleOutcome>((answer) => ({ kind: "module", id: nextRun.current++, entry, action: kept.action, answer }))
      if (outcome === "unsuitable") return false
      if (outcome === "cancelled" || "error" in outcome) finish(outcome, entry.name)
      else finishModule(outcome)
      return true
    }
    if (entry.uuid === kept.target.uuid) return true
    if (isPlace(entry)) {
      const choice = await ask<TargetChoice>((answer) => ({ kind: "target", scanned: entry, target: kept.target, answer }))
      if (choice === "switch") update({ kept: { kind: "move", target: entry } })
      if (choice !== "move") return true
    }
    if (!canMoveTo(entry, kept.target)) return false
    finish(await move(entry, kept.target), entry.name)
    return true
  }

  /** Asks on a page of its own what the label is on. That page comes back here for the next one. */
  async function openFreeLabel({ code, inventory }: FreeLabel) {
    const { kept } = latestSession.current
    const place = kept?.kind === "move" && kept.target.inventory.uuid === inventory.uuid ? kept.target.uuid : undefined
    await navigate(assignLabelPath(code, { place, external: input === "external" }))
  }

  async function handleCode(code: string) {
    const { moving } = latestSession.current
    let matches: CodeLookupMatch[]
    try {
      ({ matches } = await lookupScannedCode(code.trim(), selectedInventory))
    } catch (error) {
      const reason = getNotFoundReason(error)
      if (reason?.kind !== "label_unassigned") throw error
      if (moving) throw new Error(t("assignLabel.notAPlace", { code: formatLabelCode(reason.code), name: moving.name }), { cause: error })
      // The message of the error says that the label is free. More than that is of no use to this role.
      if (!can("edit", reason.inventory.uuid)) throw error
      return openFreeLabel(reason)
    }
    if (moving) return moveToScanned(moving, matches)
    const entry = await chooseMatch(matches)
    if (!entry) return
    const { kept } = latestSession.current
    if (kept && await runKept(kept, entry)) return
    await ask<void>((answer) => ({ kind: "actions", entry, answer }))
  }

  const bar = (
    <div className="my-4 grid gap-3 rounded-lg border bg-card p-3 text-sm">
      {session.moving && (
        <div className="flex items-center gap-2">
          <p role="status" className="min-w-0 flex-1 font-medium wrap-anywhere">{t("scanActions.scanPlace", { name: session.moving.name })}</p>
          <Button type="button" variant="ghost" size="icon" aria-label={t("scanActions.cancelMove")} onClick={() => update({ moving: null })}><X /></Button>
        </div>
      )}
      <label className="flex cursor-pointer items-center gap-3">
        <Switch name="keep-action" checked={session.keep} onCheckedChange={(keep) => update({ keep, ...(!keep && { kept: null }) })} />
        <span className="min-w-0 flex-1">
          <span className="block font-medium wrap-anywhere" data-kept={session.kept?.kind}>
            {!session.kept ? t("scanActions.keep")
              : session.kept.kind === "module" ? session.kept.action.label
              : session.kept.kind === "move" ? t("scanActions.kept.move", { place: session.kept.target.name })
              : t(session.kept.change < 0 ? "scanActions.kept.take" : "scanActions.kept.add", { amount: Math.abs(session.kept.change) })}
          </span>
          <span className="block text-xs text-muted-foreground">{t(session.kept ? "scanActions.kept.hint" : "scanActions.keepHint")}</span>
        </span>
      </label>
    </div>
  )
  const list = <ActionResults results={results} onUndo={(result) => void undo(result)} />

  const ModuleAction = question?.kind === "module"
    ? getSlotRegistrations("scan-actions").find(({ module }) => module === question.action.module)?.component
    : undefined

  // Inside of the dialog they belong to: next to it, a click into them would close it.
  const questions = (
    <>
      {question?.kind === "matches" && (
        <ScanMatchesModal matches={question.matches} onClose={() => question.answer(null)} onSelect={async (match) => question.answer(match)} />
      )}
      {question?.kind === "module" && ModuleAction && (
        <ModuleAction
          // The same code twice is two runs.
          key={question.id}
          entry={question.entry}
          busy={false}
          keep={false}
          onDone={question.answer}
          repeat={{ values: question.action.values, onStop: question.answer }}
        />
      )}
      {question?.kind === "target" && <NewTargetDialog scanned={question.scanned} target={question.target} onAnswer={question.answer} />}
      {question?.kind === "actions" ? (
        <ScanActionSheet
          entry={question.entry}
          otherInventory={question.entry.inventory.uuid !== selectedInventory}
          keep={session.keep}
          onStock={async (change, back) => {
            const outcome = await changeStock(question.entry, change, back)
            if (outcome === "done") {
              if (session.keep && !back) update({ kept: { kind: "stock", change } })
              question.answer()
            }
            return outcome
          }}
          onMove={() => { update({ moving: question.entry }); question.answer() }}
          onPutIn={() => { update({ keep: true, kept: { kind: "move", target: question.entry } }); question.answer() }}
          onOpen={() => onOpen(question.entry)}
          onModuleDone={(result) => {
            finishModule(result)
            if (session.keep && result.kept) update({ kept: { kind: "module", action: result.kept } })
            question.answer()
          }}
          onClose={question.answer}
        >
          {dialog}
        </ScanActionSheet>
      ) : dialog}
    </>
  )

  return input === "camera" ? (
    <div>
      {bar}
      <Scanner continuous waiting={question !== null || dialog !== null} onClose={onClose} onCodeDetected={handleCode} />
      {list}
      {questions}
    </div>
  ) : (
    <ExternalBarcodeScannerModal onClose={onClose} onSubmit={handleCode}>
      <div onClick={focusField}>
        {bar}
        {list}
      </div>
      {questions}
    </ExternalBarcodeScannerModal>
  )
}
