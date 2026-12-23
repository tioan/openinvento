import { useRef, useState } from "react"
import { CameraIcon, CircleAlertIcon, CircleCheckIcon, KeyboardIcon, MapPinIcon, XIcon } from "lucide-react"
import { useTranslation } from "react-i18next"

import ScanMatchesModal from "@/components/inventory/ScanMatchesModal"
import { BarcodeInputForm } from "@/components/qr-bar-code/BarcodeInputForm"
import Scanner from "@/components/qr-bar-code/Scanner"
import { Button } from "@/components/ui/button"
import type { CodeLookupMatch } from "@/utils/api/inventory"
import { isPlace, isUnanswered } from "@/utils/scan-actions"
import { lookupScannedCode } from "@/utils/scan-code"

import { errorCode, joinPath, stocktakeApi, stocktakeErrorMessage, type FoundResult, type Line, type Stocktake } from "./api"
import { isOpen } from "./lines"

export type ScanInput = "camera" | "external"
export type Here = { uuid: string; name: string }

/** Where the person was at a scan. null is the place of the stocktake. */
type Position = {
  here: Here | null
  // The last area or shelf: a box is compared with it, not with the box that was scanned before.
  around: Here | null
}
type Scan = { id: number; code: string; at: Position }
type Card = { id: number } & (FoundResult | { place: Here })

type ScanPanelProps = {
  stocktake: Stocktake
  lines: Line[]
  input: ScanInput | null
  onInput: (input: ScanInput | null) => void
  here: Here | null
  onHere: (here: Here | null) => void
  onFound: (results: FoundResult[]) => void
  onTakeBack: (line: Line) => Promise<void>
  /** Somebody else has finished it. */
  onFinished: () => void
}

/** The scanner of a stocktake: scanning a place means being there, scanning a box or an article ticks it off. */
export default function ScanPanel({ stocktake, lines, input, onInput, here, onHere, onFound, onTakeBack, onFinished }: ScanPanelProps) {
  const { t } = useTranslation()
  const nextId = useRef(0)
  // The next code of the queue can come before the page is drawn again, so it reads these from here.
  const position = useRef<Position>({ here, around: null })
  const [card, setCard] = useState<Card | null>(null)
  const [unsaved, setUnsaved] = useState<Scan[]>([])
  const [retrying, setRetrying] = useState(false)
  const [retryError, setRetryError] = useState("")
  const [question, setQuestion] = useState<{ matches: CodeLookupMatch[]; answer: (match: CodeLookupMatch | null) => void } | null>(null)

  function goTo(place: Here | null, around: Here | null) {
    position.current = { here: place, around }
    onHere(place)
  }

  /** The entry that is meant. If only one of several is still open on the list, it is that one. */
  async function choose(code: string) {
    const { matches } = await lookupScannedCode(code, stocktake.inventory)
    const own = matches.filter((match) => match.inventory.uuid === stocktake.inventory)
    if (own.length === 0) throw new Error(t("stocktake.scan.otherInventory", { name: matches[0].name }))
    if (own.length === 1) return own[0]
    const open = new Set(lines.filter(isOpen).map((line) => line.entry))
    const openOnes = own.filter((match) => open.has(match.uuid))
    if (openOnes.length === 1) return openOnes[0]
    const chosen = await new Promise<CodeLookupMatch | null>((answer) => setQuestion({ matches: own, answer }))
    setQuestion(null)
    return chosen
  }

  /** again: a scan that is sent later. The person has gone on since, so it doesn't change where they are. */
  async function send({ id, code, at }: Scan, again = false) {
    const match = await choose(code)
    if (!match) return
    const place = { uuid: match.uuid, name: match.name }
    // The place of the stocktake is where it starts, it isn't on the list itself.
    if (match.type === "area" || match.type === "shelf" || match.uuid === stocktake.place) {
      if (!again) goTo(match.uuid === stocktake.place ? null : place, match.type === "box" ? null : place)
      setCard({ id, place })
      return
    }
    // Also if ticking it off fails: the person is there.
    if (match.type === "box" && !again) goTo(place, at.around)
    const seenIn = (isPlace(match) ? at.around : at.here)?.uuid ?? stocktake.place
    const [result] = await stocktakeApi.found(stocktake.uuid, { entries: [match.uuid], seen_in: seenIn, how: "scan" })
    onFound([result])
    setCard({ id, ...result })
    // Not in Safari.
    navigator.vibrate?.(60)
  }

  function explain(reason: unknown) {
    if (errorCode(reason) === "stocktake_finished") onFinished()
    // Whoever scans on is at the place of the stocktake again.
    if (errorCode(reason) === "invalid_parameter") goTo(null, null)
    return new Error(stocktakeErrorMessage(t, reason))
  }

  async function handleCode(value: string) {
    const scan = { id: nextId.current++, code: value.trim(), at: position.current }
    try {
      await send(scan)
    } catch (reason) {
      setCard(null)
      // Ticking off twice does no harm, so it doesn't matter whether it arrived.
      if (isUnanswered(reason)) setUnsaved((current) => [...current, scan])
      else throw explain(reason)
    }
  }

  async function retry() {
    setRetrying(true)
    setRetryError("")
    for (const scan of unsaved) {
      try {
        await send(scan, true)
      } catch (reason) {
        if (isUnanswered(reason)) break
        setRetryError(`${scan.code}: ${explain(reason).message}`)
      }
      setUnsaved((current) => current.filter(({ id }) => id !== scan.id))
    }
    setRetrying(false)
  }

  const toggle = (kind: ScanInput) => onInput(input === kind ? null : kind)
  const start = stocktake.place_name || t("stocktake.wholeInventory")

  return (
    <section className="grid gap-4 rounded-xl border bg-card p-4" aria-label={t("stocktake.scan.title")}>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" variant={input === "camera" ? "default" : "outline"} aria-pressed={input === "camera"} onClick={() => toggle("camera")}>
          <CameraIcon />{t("stocktake.scan.camera")}
        </Button>
        <Button type="button" variant={input === "external" ? "default" : "outline"} aria-pressed={input === "external"} onClick={() => toggle("external")}>
          <KeyboardIcon />{t("stocktake.scan.external")}
        </Button>
      </div>

      <div className="flex items-center gap-2 text-sm">
        <MapPinIcon className="size-4 shrink-0 text-primary" />
        <p className="min-w-0 flex-1 wrap-anywhere" data-here={here?.uuid ?? ""}>{t("stocktake.scan.here", { place: here?.name ?? start })}</p>
        {here && (
          <Button type="button" variant="ghost" size="icon" aria-label={t("stocktake.scan.leave", { place: here.name })} title={t("stocktake.scan.leave", { place: here.name })} onClick={() => goTo(null, null)}>
            <XIcon />
          </Button>
        )}
      </div>

      {input === "camera" && <Scanner continuous waiting={question !== null} onClose={() => onInput(null)} onCodeDetected={handleCode} />}
      {input === "external" && <BarcodeInputForm onSubmit={handleCode} />}

      {/* Always there, so that screen readers announce the first one too. */}
      <div aria-live="polite">
        {card && <LastScan key={card.id} card={card} onTakeBack={onTakeBack} onTakenBack={() => setCard(null)} />}
      </div>

      {unsaved.length > 0 && (
        <div role="alert" className="grid justify-items-start gap-2 rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm">
          <p className="wrap-anywhere">{t("stocktake.scan.unsaved", { count: unsaved.length, codes: unsaved.map(({ code }) => code).join(", ") })}</p>
          <Button type="button" variant="outline" size="sm" disabled={retrying} onClick={() => void retry()}>{t("stocktake.retry")}</Button>
        </div>
      )}
      {retryError && <p role="alert" className="text-sm wrap-anywhere text-destructive">{retryError}</p>}

      {question && <ScanMatchesModal matches={question.matches} onClose={() => question.answer(null)} onSelect={async (match) => question.answer(match)} />}
    </section>
  )
}

function LastScan({ card, onTakeBack, onTakenBack }: { card: Card; onTakeBack: (line: Line) => Promise<void>; onTakenBack: () => void }) {
  const { t, i18n } = useTranslation()
  const [busy, setBusy] = useState(false)
  if ("place" in card) {
    return <p className="flex items-center gap-2 rounded-lg border p-3 text-sm" data-scan="place"><MapPinIcon className="size-5 shrink-0 text-primary" />{t("stocktake.scan.nowHere", { place: card.place.name })}</p>
  }
  const { line, already, elsewhere } = card
  const wrong = elsewhere || !line.expected
  const time = line.found_at && new Date(line.found_at).toLocaleTimeString(i18n.language, { timeStyle: "short" })
  const Icon = wrong ? CircleAlertIcon : CircleCheckIcon

  async function takeBack() {
    setBusy(true)
    await onTakeBack(line)
    onTakenBack()
  }

  return (
    <div className="flex items-start gap-3 rounded-lg border p-3 text-sm" data-scan={already ? "already" : wrong ? "elsewhere" : "found"}>
      <Icon className={`mt-0.5 size-5 shrink-0 ${wrong ? "text-amber-600 dark:text-amber-500" : "text-emerald-600 dark:text-emerald-500"}`} />
      <div className="min-w-0 flex-1 wrap-anywhere">
        <p className="font-medium">{line.name}</p>
        <p className="text-muted-foreground">
          {!already ? t("stocktake.scan.found")
            : line.found_by ? t("stocktake.scan.alreadyBy", { name: line.found_by.name, time }) : t("stocktake.scan.already", { time })}
        </p>
        {elsewhere && <p>{line.now?.path.length ? t("stocktake.belongsTo", { place: joinPath(line.now.path) }) : t("stocktake.belongsNowhere")}</p>}
        {!line.expected && <p>{t("stocktake.unexpected")}</p>}
      </div>
      {!already && <Button type="button" variant="outline" size="sm" disabled={busy} onClick={() => void takeBack()}>{t("stocktake.takeBack")}</Button>}
    </div>
  )
}
