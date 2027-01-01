import { useCallback, useEffect, useRef, useState, type FormEvent } from "react"
import { Plus, ScanLine, X } from "lucide-react"
import { useTranslation } from "react-i18next"

import { BarcodeInputForm } from "@/components/qr-bar-code/BarcodeInputForm"
import Scanner from "@/components/qr-bar-code/Scanner"
import { Button } from "@/components/ui/button"
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { inventoryApi, type NewPiece, type PiecesState } from "@/utils/api/inventory"
import { pieceError, pieceErrorMessage, pieceName, piecesInStock } from "@/utils/pieces"

type RecordPiecesDialogProps = {
  article: string
  quantity: number
  state: PiecesState
  /** The serial number in the category field, which the first pieces take over. */
  fieldNumber: string
  /** The quantity that is typed into the page but not saved yet, or null. */
  unsavedQuantity: number | null
  /** Stores what was typed into that field, called before the first pieces are saved. */
  onBeforeFirst: () => Promise<void>
  onChange: (state: PiecesState) => void
  onClose: () => void
}

const sameNumber = (first: string, second: string) => first.trim().toLowerCase() === second.trim().toLowerCase()

/** Records one piece after the other, by hand, keyboard scanner or camera. Every piece is saved at once. */
export function RecordPiecesDialog({ article, quantity, state, fieldNumber, unsavedQuantity, onBeforeFirst, onChange, onClose }: RecordPiecesDialogProps) {
  const { t } = useTranslation()
  const [recordedHere, setRecordedHere] = useState<string[]>([])
  // Pieces that need a higher stock, and pieces that are recorded as gone: both wait for an answer.
  const [withoutRoom, setWithoutRoom] = useState<NewPiece[]>([])
  const [goneMatches, setGoneMatches] = useState<{ uuid: string; serialNumber: string }[]>([])
  const [cameraOpen, setCameraOpen] = useState(false)
  const [note, setNote] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const inputArea = useRef<HTMLDivElement>(null)
  const lastFromCamera = useRef("")

  const recorded = piecesInStock(state).length
  const complete = recorded >= quantity
  const offerField = state.pieces.length === 0 && fieldNumber !== "" && withoutRoom.length === 0
  const raisedStock = Math.max(quantity, recorded + withoutRoom.length)
  const message = (reason: unknown) => pieceErrorMessage(t, reason, t("articles.pieces.errors.save"))

  function changeState(next: PiecesState) {
    const known = new Set(state.pieces.map((piece) => piece.uuid))
    const added = next.pieces.map((piece) => piece.uuid).filter((uuid) => !known.has(uuid))
    // A set: the next scan can be saved before this page has seen the last one.
    setRecordedHere((current) => [...new Set([...current, ...added])])
    onChange(next)
    if (piecesInStock(next).length >= next.quantity) setCameraOpen(false)
  }

  async function add(pieces: NewPiece[], raiseStock = false) {
    if (state.pieces.length === 0) await onBeforeFirst()
    changeState(await inventoryApi.addPieces(article, { pieces, raise_stock: raiseStock, take_field: true }))
  }

  /** Throws for errors that the input or the camera shows. Questions are asked in the dialog instead. */
  async function record(piece: NewPiece) {
    setError("")
    try {
      await add([piece])
    } catch (reason) {
      const { code, params } = pieceError(reason)
      if (code === "more_pieces_than_stock") {
        setCameraOpen(false)
        setWithoutRoom((current) =>
          current.some((waiting) => piece.serial_number && sameNumber(waiting.serial_number, piece.serial_number)) ? current : [...current, piece])
      } else if (code === "serial_number_exists" && params?.gone === true) {
        const uuid = String(params.piece)
        setGoneMatches((current) =>
          current.some((match) => match.uuid === uuid) ? current : [...current, { uuid, serialNumber: piece.serial_number }])
      } else {
        throw new Error(message(reason), { cause: reason })
      }
    }
  }

  function removeGoneMatch(uuid: string) {
    setGoneMatches((current) => current.filter((match) => match.uuid !== uuid))
    focusInput()
  }

  async function run(action: () => Promise<void>) {
    setBusy(true)
    setError("")
    try {
      await action()
    } catch (reason) {
      setError(message(reason))
    } finally {
      setBusy(false)
    }
  }

  /** After an answer the next scan goes into the input again. */
  const focusInput = () => inputArea.current?.querySelector("input")?.focus()

  function submitNote(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void run(async () => {
      await record({ serial_number: "", note: note.trim() })
      setNote("")
    })
  }

  // The camera restarts when its callbacks change, so they stay the same.
  const latestRecord = useRef(record)
  useEffect(() => { latestRecord.current = record })
  const recordNumber = useCallback((code: string) => latestRecord.current({ serial_number: code, note: "" }), [])
  const recordFromCamera = useCallback(async (code: string) => {
    // The camera reads the same label again as soon as one picture was blurred.
    if (sameNumber(code, lastFromCamera.current)) return
    await latestRecord.current({ serial_number: code, note: "" })
    lastFromCamera.current = code
  }, [])
  const closeCamera = useCallback(() => setCameraOpen(false), [])

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose() }}>
      <DialogContent showCloseButton={false} className="flex h-full max-h-[100dvh] w-full max-w-none flex-col rounded-none p-4 sm:h-auto sm:max-h-[90dvh] sm:max-w-lg sm:rounded-xl sm:p-6">
        <DialogHeader className="flex-row items-start justify-between gap-4">
          <div className="min-w-0">
            <DialogTitle>{t("articles.pieces.record")}</DialogTitle>
            <DialogDescription className="mt-2" aria-live="polite">
              {t("articles.pieces.recorded", { recorded, quantity })}
              {complete && recorded > 0 && ` · ${t("articles.pieces.complete")}`}
            </DialogDescription>
          </div>
          <DialogClose render={<Button aria-label={t("articles.pieces.close")} size="icon" variant="ghost" />}>
            <X />
          </DialogClose>
        </DialogHeader>

        <div className="grid min-h-0 grid-cols-1 content-start gap-4 overflow-y-auto p-1">
          {error && <p role="alert" className="rounded-lg bg-destructive/10 p-3 text-sm text-destructive">{error}</p>}

          {unsavedQuantity !== null && unsavedQuantity !== quantity && (
            <p className="rounded-lg border p-3 text-sm">
              {t("articles.pieces.unsavedQuantity", { quantity, unsaved: unsavedQuantity })}
            </p>
          )}

          {withoutRoom.length > 0 && (
            <div role="alert" className="grid gap-3 rounded-lg border border-amber-500/50 bg-amber-500/10 p-3">
              <p className="wrap-anywhere">
                {t("articles.pieces.noRoom", { pieces: withoutRoom.map(pieceName).join(", "), quantity })}
              </p>
              <div className="flex flex-wrap gap-2">
                <Button type="button" disabled={busy} onClick={() => void run(async () => {
                  await add(withoutRoom, true)
                  // Others can have been scanned in the meantime.
                  setWithoutRoom((current) => current.filter((piece) => !withoutRoom.includes(piece)))
                  focusInput()
                })}>
                  {t("articles.pieces.raiseStock", { quantity: raisedStock })}
                </Button>
                <Button type="button" variant="outline" disabled={busy} onClick={() => { setWithoutRoom([]); focusInput() }}>
                  {t("articles.pieces.discard")}
                </Button>
              </div>
            </div>
          )}

          {goneMatches.map((goneMatch) => (
            <div key={goneMatch.uuid} role="alert" className="grid gap-3 rounded-lg border border-amber-500/50 bg-amber-500/10 p-3">
              <p className="wrap-anywhere">
                {t("articles.pieces.isGone", { piece: goneMatch.serialNumber })}
                {complete && ` ${t("articles.pieces.stockRises", { quantity: quantity + 1 })}`}
              </p>
              <div className="flex flex-wrap gap-2">
                <Button type="button" disabled={busy} onClick={() => void run(async () => {
                  changeState(await inventoryApi.movePiece(goneMatch.uuid, "back", complete))
                  setRecordedHere((current) => [...new Set([...current, goneMatch.uuid])])
                  removeGoneMatch(goneMatch.uuid)
                })}>
                  {t("articles.pieces.back")}
                </Button>
                <Button type="button" variant="outline" disabled={busy} onClick={() => removeGoneMatch(goneMatch.uuid)}>
                  {t("articles.pieces.leaveGone")}
                </Button>
              </div>
            </div>
          ))}

          {offerField ? (
            <div className="grid gap-3">
              <p className="wrap-anywhere">{t("articles.pieces.takeField", { number: fieldNumber })}</p>
              <Button type="button" className="w-fit" disabled={busy} onClick={() => void run(() => record({ serial_number: fieldNumber, note: "" }))}>
                {t("articles.pieces.takeFieldConfirm")}
              </Button>
            </div>
          ) : (
            // This stays while a question is open, because a scanner may already have sent the next numbers.
            <div ref={inputArea} className="grid grid-cols-1 gap-4">
              <BarcodeInputForm
                onSubmit={recordNumber}
                label={t("articles.pieces.serialNumber")}
                placeholder={t("articles.pieces.scanOrType")}
                submitLabel={t("articles.pieces.add")}
                icon={<Plus />}
                maxLength={100}
              />
              {cameraOpen ? (
                <Scanner onCodeDetected={recordFromCamera} onClose={closeCamera} />
              ) : (
                <Button type="button" variant="outline" className="w-fit" onClick={() => setCameraOpen(true)}>
                  <ScanLine /> {t("articles.pieces.camera")}
                </Button>
              )}
              <details>
                <summary className="cursor-pointer text-sm text-muted-foreground">{t("articles.pieces.withoutNumber")}</summary>
                <form className="mt-2 flex gap-2" onSubmit={submitNote}>
                  <Input
                    aria-label={t("articles.pieces.note")}
                    placeholder={t("articles.pieces.notePlaceholder")}
                    className="h-9 min-w-0 flex-1"
                    maxLength={200}
                    value={note}
                    onChange={(event) => setNote(event.target.value)}
                  />
                  <Button type="submit" className="h-9" disabled={busy || !note.trim()}><Plus /> {t("articles.pieces.add")}</Button>
                </form>
              </details>
            </div>
          )}

          {recordedHere.length > 0 && (
            <ul aria-label={t("articles.pieces.recordedNow")} className="divide-y rounded-lg border">
              {recordedHere.toReversed().map((uuid) => {
                const piece = state.pieces.find((item) => item.uuid === uuid)
                return piece && (
                  <li key={uuid} className="p-2 wrap-anywhere">{pieceName(piece)}</li>
                )
              })}
            </ul>
          )}
        </div>

        <Button type="button" variant="outline" className="shrink-0" onClick={onClose}>{t("articles.pieces.done")}</Button>
      </DialogContent>
    </Dialog>
  )
}
