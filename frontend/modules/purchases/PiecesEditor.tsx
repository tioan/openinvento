import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react"
import { useTranslation } from "react-i18next"
import { PlusIcon, ScanLineIcon, XIcon } from "lucide-react"

import Scanner from "@/components/qr-bar-code/Scanner"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { pieceName } from "@/utils/pieces"

import type { ArticlePiece, LineKind } from "./api"
import type { PieceDraft, TypedPiece } from "./drafts"

type Props = {
  // Bought pieces are new or were gone. Those of an older purchase can be recorded already.
  kind: LineKind
  pieces: PieceDraft[]
  // How many the line can have.
  max: number
  // The pieces the article has already.
  recorded: ArticlePiece[]
  // The serial number in the article's own field, which becomes a piece as well.
  fieldNumber: string | null
  // Kept by the form, which doesn't save while something typed isn't added.
  typed: TypedPiece
  onChange: (pieces: PieceDraft[]) => void
  onType: (typed: TypedPiece) => void
}

const sameNumber = (first: string, second: string) => first.trim().toLowerCase() === second.trim().toLowerCase()

/** Which pieces a line has: typed, scanned, or chosen from those the article has already. Saved with the form. */
export default function PiecesEditor({ kind, pieces, max, recorded, fieldNumber, typed, onChange, onType }: Props) {
  const { t } = useTranslation()
  const { number, note } = typed
  const [cameraOpen, setCameraOpen] = useState(false)
  const [error, setError] = useState("")
  const lastFromCamera = useRef("")

  const full = pieces.length >= max
  const chosen = new Set(pieces.map(({ piece }) => piece))
  const choices = recorded.filter(({ uuid, gone }) => !chosen.has(uuid) && (kind === "document" || gone))

  const choose = (piece: ArticlePiece) =>
    onChange([...pieces, { key: piece.uuid, piece: piece.uuid, serial_number: piece.serial_number, note: piece.note, gone: piece.gone, warranty: "" }])

  /** Returns what is wrong with the number, or nothing. */
  function add(serialNumber: string, text = "") {
    if (serialNumber && pieces.some((piece) => sameNumber(piece.serial_number, serialNumber))) return t("purchases.pieces.twice", { number: serialNumber })
    const known = serialNumber ? recorded.find((piece) => sameNumber(piece.serial_number, serialNumber)) : undefined
    if (known && kind === "stock" && !known.gone) return t("purchases.pieces.inStock", { number: serialNumber })
    if (known) choose(known)
    else onChange([...pieces, { key: crypto.randomUUID(), piece: null, serial_number: serialNumber, note: text, gone: false, warranty: "" }])
    return ""
  }

  function addTyped() {
    const serialNumber = number.trim()
    if (!serialNumber) return
    setError(add(serialNumber))
    onType({ ...typed, number: "" })
  }

  function addNote() {
    if (!note.trim()) return
    add("", note.trim())
    onType({ ...typed, note: "" })
  }

  /** A keyboard scanner ends each number with Enter, which must not send the whole form. */
  const onEnter = (action: () => void) => (event: KeyboardEvent) => {
    if (event.key !== "Enter") return
    event.preventDefault()
    action()
  }

  // The camera restarts when its callbacks change, so they stay the same.
  const latestAdd = useRef(add)
  useEffect(() => { latestAdd.current = add })
  const addFromCamera = useCallback(async (code: string) => {
    // The camera reads the same label again as soon as one picture was blurred.
    if (sameNumber(code, lastFromCamera.current)) return
    lastFromCamera.current = code
    const problem = latestAdd.current(code.trim())
    if (problem) throw new Error(problem)
  }, [])
  const closeCamera = useCallback(() => setCameraOpen(false), [])

  const change = (key: string, changes: Partial<PieceDraft>) => onChange(pieces.map((piece) => piece.key === key ? { ...piece, ...changes } : piece))

  /** Closes the camera too. It would add the same label again at once, or ignore it for good. */
  function remove(removed: string) {
    setCameraOpen(false)
    setError("")
    onChange(pieces.filter(({ key }) => key !== removed))
  }

  return (
    <div className="grid min-w-0 grid-cols-1 gap-3">
      <p className="font-medium" aria-live="polite">{t("purchases.pieces.count", { count: pieces.length, max })}</p>
      {fieldNumber && <p className="text-muted-foreground wrap-anywhere">{t("purchases.pieces.takesField", { number: fieldNumber })}</p>}
      {pieces.length > 0 && (
        <ul className="divide-y rounded-lg border" aria-label={t("purchases.pieces.title")}>
          {pieces.map((piece) => (
            <li key={piece.key} className="grid gap-2 p-2">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0 pt-1 wrap-anywhere">
                  {pieceName(piece)}
                  {piece.serial_number && piece.note && <span className="block text-muted-foreground">{piece.note}</span>}
                  {piece.gone && <span className="block text-muted-foreground">{t(kind === "stock" ? "purchases.pieces.comesBack" : "articles.pieces.noLongerInStock")}</span>}
                </div>
                <Button type="button" variant="ghost" size="icon-sm" aria-label={t("purchases.pieces.leaveOut", { piece: pieceName(piece) })} onClick={() => remove(piece.key)}><XIcon /></Button>
              </div>
              <details>
                <summary className="cursor-pointer text-muted-foreground">{t("purchases.warranty.own")}</summary>
                <Input type="date" className="mt-2 w-44" aria-label={t("purchases.warranty.of", { piece: pieceName(piece) })} value={piece.warranty} onChange={(event) => change(piece.key, { warranty: event.target.value })} />
              </details>
            </li>
          ))}
        </ul>
      )}
      {error && <p role="alert" className="text-destructive wrap-anywhere">{error}</p>}
      {!full && (
        <>
          <div className="flex gap-2">
            <Input
              className="h-9 min-w-0 flex-1" aria-label={t("articles.pieces.serialNumber")} placeholder={t("articles.pieces.scanOrType")} maxLength={100} autoComplete="off"
              value={number} onChange={(event) => { onType({ ...typed, number: event.target.value }); setError("") }} onKeyDown={onEnter(addTyped)}
            />
            <Button type="button" variant="outline" className="h-9" disabled={!number.trim()} onClick={addTyped}><PlusIcon />{t("articles.pieces.add")}</Button>
          </div>
          {cameraOpen
            ? <Scanner onCodeDetected={addFromCamera} onClose={closeCamera} />
            : <Button type="button" variant="outline" className="justify-self-start" onClick={() => { lastFromCamera.current = ""; setCameraOpen(true) }}><ScanLineIcon />{t("articles.pieces.camera")}</Button>}
          {choices.length > 0 && (
            <details open={kind === "document"}>
              <summary className="cursor-pointer text-muted-foreground">{t(kind === "document" ? "purchases.pieces.chooseRecorded" : "purchases.pieces.chooseGone")}</summary>
              <ul className="mt-2 max-h-48 divide-y overflow-y-auto rounded-lg border">
                {choices.map((piece) => (
                  <li key={piece.uuid}>
                    <button type="button" className="flex w-full items-start gap-2 p-2 text-left hover:bg-muted/50" onClick={() => { setError(""); choose(piece) }}>
                      <PlusIcon className="mt-0.5 size-4 shrink-0" />
                      <span className="min-w-0 wrap-anywhere">
                        {pieceName(piece)}
                        {(piece.gone || piece.purchased) && (
                          <span className="block text-muted-foreground">
                            {[piece.gone && t("articles.pieces.noLongerInStock"), piece.purchased && t("purchases.pieces.purchased")].filter(Boolean).join(" · ")}
                          </span>
                        )}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </details>
          )}
          <details>
            <summary className="cursor-pointer text-muted-foreground">{t("articles.pieces.withoutNumber")}</summary>
            <div className="mt-2 flex gap-2">
              <Input
                className="h-9 min-w-0 flex-1" aria-label={t("articles.pieces.note")} placeholder={t("articles.pieces.notePlaceholder")} maxLength={200}
                value={note} onChange={(event) => onType({ ...typed, note: event.target.value })} onKeyDown={onEnter(addNote)}
              />
              <Button type="button" variant="outline" className="h-9" disabled={!note.trim()} onClick={addNote}><PlusIcon />{t("articles.pieces.add")}</Button>
            </div>
          </details>
        </>
      )}
    </div>
  )
}
