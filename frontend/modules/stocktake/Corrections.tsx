import { useState, type FormEvent } from "react"
import { FolderInputIcon } from "lucide-react"
import { useTranslation } from "react-i18next"

import { GonePiecesDialog } from "@/components/inventory/articles/gone-pieces-dialog"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { inventoryApi, type Piece } from "@/utils/api/inventory"
import { announceArticleQuantity } from "@/utils/article-quantity"
import { pieceError } from "@/utils/pieces"

import { errorCode, stocktakeApi, stocktakeErrorMessage, type Line } from "./api"
import type { Here } from "./ScanPanel"

const MAX_COUNT = 1_000_000

type CorrectionsProps = {
  stocktake: string
  line: Line
  /** Where it can be moved to, because it was seen there. */
  target?: Here | null
  /** Shows a changed line. moved: also what is in it is somewhere else now. */
  onChange: (line: Line, moved: boolean) => void
  /** The list isn't up to date any more, for example because somebody has finished. */
  onOutdated: () => void
  /** The number is stored, so the scanner can go on. */
  onCounted?: () => void
}

type PiecesQuestion = { pieces: Piece[]; count: number; unrecorded: number; quantity: number; resolve: (gone: string[] | null) => void }

/** Puts one entry right: where it is, how many pieces are here, and that it isn't lost after all. */
export default function Corrections({ stocktake, line, target, onChange, onOutdated, onCounted }: CorrectionsProps) {
  const { t } = useTranslation()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [counting, setCounting] = useState(false)
  const [value, setValue] = useState("")
  // Somebody else was faster: their number and one's own.
  const [conflict, setConflict] = useState<{ theirs: number; name: string | null; mine: number } | null>(null)
  const [question, setQuestion] = useState<PiecesQuestion | null>(null)
  const { moved, count, lost, now } = line
  const found = line.found_at !== null
  const number = Number(value)
  const valid = value.trim() !== "" && Number.isInteger(number) && number >= 0 && number <= MAX_COUNT

  async function run(action: () => Promise<void>) {
    setBusy(true)
    setError("")
    try {
      await action()
    } catch (reason) {
      setError(stocktakeErrorMessage(t, reason))
      if (["stocktake_finished", "stocktake_stock_changed", "entry_moved_meanwhile"].includes(errorCode(reason) ?? "")) onOutdated()
    } finally {
      setBusy(false)
    }
  }

  const move = (parent: string | null) => run(async () => {
    onChange(await stocktakeApi.move(stocktake, line.entry, parent, now?.parent ?? null), true)
  })

  // Nobody has seen it yet, so undoing the move doesn't tick it off.
  const moveBack = (parent: string | null) => found ? move(parent) : run(async () => {
    const { lines } = await stocktakeApi.moveMissing(stocktake, [line.entry], parent, now?.parent ?? null)
    onChange(lines[0], true)
  })

  function showCount(changed: Line) {
    if (changed.now?.quantity !== undefined) announceArticleQuantity({ article: changed.entry, quantity: changed.now.quantity })
    onChange(changed, false)
  }

  /** Which recorded pieces are missing with this number. null if the person changed their mind. */
  async function askForPieces(counted: number) {
    if (now?.quantity === undefined) return []
    // A second count replaces the first one, so this starts from the stock before that.
    const before = now.quantity - (count?.change ?? 0)
    const quantity = counted + (now.lent ?? 0)
    if (quantity >= before) return []
    const { pieces } = await inventoryApi.getPieces(line.entry)
    const recorded = pieces.filter((piece) => piece.gone_at === null || count?.gone.includes(piece.uuid))
    if (recorded.length === 0) return []
    const gone = await new Promise<string[] | null>((resolve) => setQuestion({
      pieces: recorded, count: before - quantity, unrecorded: Math.max(before - recorded.length, 0), quantity, resolve,
    }))
    setQuestion(null)
    return gone
  }

  const save = (counted: number, previous = count?.counted ?? null) => run(async () => {
    const gone = await askForPieces(counted)
    if (gone === null) return
    try {
      showCount(await stocktakeApi.count(stocktake, { entry: line.entry, counted, previous, expected: conflict ? null : now?.here ?? null, gone }))
    } catch (reason) {
      const { code, params } = pieceError(reason)
      if (code !== "stocktake_counted_meanwhile") throw reason
      // Their pieces and stock are needed for the next try.
      onOutdated()
      setConflict({ theirs: Number(params?.counted), name: params?.name as string | null, mine: counted })
      return
    }
    setConflict(null)
    setCounting(false)
    setValue("")
    onCounted?.()
  })

  const undoLost = () => run(async () => showCount(await stocktakeApi.undoLost(stocktake, line.entry)))
  const undoCount = () => run(async () => showCount(await stocktakeApi.undoCount(stocktake, line.entry)))

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (valid) void save(number)
  }

  const small = { type: "button", size: "sm", variant: "outline", disabled: busy, className: "h-auto min-h-8 whitespace-normal" } as const
  const canMove = target && !moved && now && now.parent !== target.uuid
  const asking = counting || (now?.ask && !count)

  return (
    <div className="grid justify-items-start gap-2 text-sm" data-corrections={line.entry}>
      {canMove && <Button {...small} variant="default" onClick={() => void move(target.uuid)}><FolderInputIcon />{t("stocktake.move.here", { place: target.name })}</Button>}
      {moved && (
        <div className="flex flex-wrap items-center gap-2" data-moved>
          <p className="wrap-anywhere">{moved.from ? t("stocktake.move.done", { from: moved.from_name, to: moved.to_name }) : t("stocktake.move.doneLoose", { to: moved.to_name })}</p>
          {target && now && now.parent !== target.uuid && <Button {...small} onClick={() => void move(target.uuid)}>{t("stocktake.move.here", { place: target.name })}</Button>}
          <Button {...small} onClick={() => void moveBack(moved.from)}>{t("stocktake.move.undo")}</Button>
        </div>
      )}

      {lost && (
        <div className="flex flex-wrap items-center gap-2" data-lost={lost.pieces}>
          <p>{t("stocktake.lost.done", { count: lost.pieces })}</p>
          <Button {...small} variant={found ? "default" : "outline"} onClick={() => void undoLost()}>{t(found ? "stocktake.lost.isThere" : "stocktake.lost.undo")}</Button>
        </div>
      )}

      {found && !lost && (conflict ? (
        <div role="alert" className="grid gap-2 rounded-lg border border-amber-600/40 p-3">
          <p>{t(conflict.name ? "stocktake.count.conflict" : "stocktake.count.conflictUnknown", conflict)}</p>
          <div className="flex flex-wrap gap-2">
            <Button {...small} onClick={() => void save(conflict.theirs + conflict.mine, conflict.theirs)}>{t("stocktake.count.add", { sum: conflict.theirs + conflict.mine })}</Button>
            <Button {...small} onClick={() => void save(conflict.mine, conflict.theirs)}>{t("stocktake.count.replace", { count: conflict.mine })}</Button>
            <Button {...small} variant="ghost" onClick={() => { setConflict(null); setCounting(false); setValue("") }}>{t("stocktake.count.keep", { count: conflict.theirs })}</Button>
          </div>
        </div>
      ) : (
        <>
          {count && (
            <div className="flex flex-wrap items-center gap-2" data-counted={count.counted}>
              <p>{t("stocktake.count.done", { counted: count.counted, expected: count.before - count.lent })}</p>
              {!counting && <Button {...small} onClick={() => setCounting(true)}>{t("stocktake.count.again")}</Button>}
              <Button {...small} onClick={() => void undoCount()}>{t("stocktake.count.undo")}</Button>
            </div>
          )}
          {asking && now?.here !== undefined && (
            <form className="flex flex-wrap items-center gap-2" onSubmit={submit}>
              <p className="w-full">
                {t("stocktake.count.expected", { count: now.here })}
                {now.lent ? ` ${t("stocktake.count.lent", { count: now.lent })}` : ""}
              </p>
              {!count && <Button {...small} variant="default" onClick={() => void save(now.here ?? 0)}>{t("stocktake.count.right", { count: now.here })}</Button>}
              <Input
                type="number" inputMode="numeric" min={0} max={MAX_COUNT} step={1} name="stocktake-count" className="w-24" disabled={busy}
                aria-label={t("stocktake.count.label", { name: line.name })} placeholder={t("stocktake.count.other")} value={value} onChange={(event) => setValue(event.target.value)}
              />
              <Button {...small} type="submit" disabled={busy || !valid}>{t("stocktake.save")}</Button>
            </form>
          )}
          {!asking && !count && now?.here !== undefined && <Button {...small} variant="ghost" onClick={() => setCounting(true)}>{t("stocktake.count.open")}</Button>}
        </>
      ))}

      {error && <p role="alert" className="wrap-anywhere text-destructive">{error}</p>}
      {question && <GonePiecesDialog {...question} onCancel={() => question.resolve(null)} onConfirm={question.resolve} />}
    </div>
  )
}
