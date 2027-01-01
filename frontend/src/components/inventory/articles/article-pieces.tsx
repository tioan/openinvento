import { useEffect, useState, type FormEvent, type ReactNode } from "react"
import { Pencil, ScanLine, Trash2, Undo2 } from "lucide-react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import { askConfirm } from "@/components/confirm/confirm"
import { RecordPiecesDialog } from "@/components/inventory/articles/record-pieces-dialog"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { useCan } from "@/hooks/use-can"
import { inventoryApi, type Piece, type PiecesState } from "@/utils/api/inventory"
import { entryPagePath } from "@/utils/entry-path"
import { pieceErrorMessage, pieceName, piecesInStock } from "@/utils/pieces"

type ArticlePiecesProps = {
  article: string
  /** The quantity of the article, which can change without the pieces. */
  quantity: number
  state: PiecesState
  /** The piece that a scan or a search has found. */
  highlighted: string | null
  /** The serial number in the category field as it is typed now. */
  getFieldNumber: () => string
  /** The quantity that is typed into the page but not saved yet, or null. */
  getUnsavedQuantity: () => number | null
  onBeforeFirst: () => Promise<void>
  onChange: (state: PiecesState) => void
}

/** The pieces of an article with their serial numbers. Changes are saved at once, apart from the form of the page. */
export function ArticlePieces({ article, quantity, state, highlighted, getFieldNumber, getUnsavedQuantity, onBeforeFirst, onChange }: ArticlePiecesProps) {
  const { t, i18n } = useTranslation()
  const canEdit = useCan("edit")
  // What was typed into the page when the dialog was opened, or null while it's closed.
  const [recording, setRecording] = useState<{ fieldNumber: string; unsavedQuantity: number | null } | null>(null)
  const [moving, setMoving] = useState<Piece | null>(null)
  const [editing, setEditing] = useState<Piece | null>(null)
  const [error, setError] = useState("")

  const inStock = piecesInStock(state)
  const gone = state.pieces.filter((piece) => piece.gone_at !== null)
  const tooMany = inStock.length > quantity

  useEffect(() => {
    if (highlighted) document.getElementById(`piece-${highlighted}`)?.scrollIntoView({ block: "center" })
  }, [highlighted])

  async function remove(piece: Piece) {
    if (!await askConfirm({
      title: t("articles.pieces.deleteQuestion.title"),
      text: [t("articles.pieces.deleteQuestion.text", { piece: pieceName(piece) }), t("articles.pieces.deleteQuestion.hint")],
      action: t("actions.delete"),
      destructive: true,
    })) return
    setError("")
    try {
      await inventoryApi.deletePiece(piece.uuid)
      onChange(await inventoryApi.getPieces(article))
    } catch (reason) {
      setError(pieceErrorMessage(t, reason, t("articles.pieces.errors.save")))
    }
  }

  const row = (piece: Piece, move: ReactNode) => (
    <li
      key={piece.uuid}
      id={`piece-${piece.uuid}`}
      aria-current={piece.uuid === highlighted || undefined}
      className="flex flex-wrap items-center gap-2 rounded-lg border bg-background p-3 aria-current:ring-2 aria-current:ring-primary"
    >
      <div className="min-w-40 flex-1 text-sm wrap-anywhere">
        <p className={piece.serial_number ? "font-medium" : "text-muted-foreground"}>
          {piece.serial_number || t("articles.pieces.noNumber")}
        </p>
        {piece.note && <p>{piece.note}</p>}
        {piece.gone_at && (
          <p className="text-xs text-muted-foreground">
            {t("articles.pieces.goneSince", { date: new Date(piece.gone_at).toLocaleDateString(i18n.language) })}
          </p>
        )}
        {piece.other_entries.length > 0 && (
          <p className="text-xs text-amber-700 dark:text-amber-400">
            {t("articles.pieces.alsoIn")}{" "}
            {piece.other_entries.map((entry, index) => (
              <span key={entry.uuid}>
                {index > 0 && ", "}
                <Link className="underline" to={entryPagePath(entry.type, entry.uuid)}>{entry.name}</Link>
              </span>
            ))}
          </p>
        )}
      </div>
      {canEdit && <div className="flex items-center gap-1">
        {move}
        <Button type="button" variant="ghost" size="icon" aria-label={t("articles.pieces.edit", { piece: pieceName(piece) })} onClick={() => setEditing(piece)}>
          <Pencil />
        </Button>
        <Button type="button" variant="ghost" size="icon" className="hover:text-destructive" aria-label={t("articles.pieces.delete", { piece: pieceName(piece) })} onClick={() => void remove(piece)}>
          <Trash2 />
        </Button>
      </div>}
    </li>
  )

  return (
    <>
      {state.pieces.length === 0 ? canEdit && (
        <Button type="button" variant="outline" className="mt-8" onClick={() => setRecording({ fieldNumber: getFieldNumber(), unsavedQuantity: getUnsavedQuantity() })}>
          <ScanLine /> {t("articles.pieces.record")}
        </Button>
      ) : (
        <section className="mt-8 grid grid-cols-1 gap-4 rounded-xl border bg-muted/15 p-4 sm:p-5" aria-labelledby="article-pieces-heading">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 id="article-pieces-heading" className="text-sm font-semibold">{t("articles.pieces.title")}</h2>
              <p className="text-sm text-muted-foreground">{t("articles.pieces.recorded", { recorded: inStock.length, quantity })}</p>
            </div>
            {canEdit && <Button type="button" variant="outline" onClick={() => setRecording({ fieldNumber: "", unsavedQuantity: getUnsavedQuantity() })}>
              <ScanLine /> {t("articles.pieces.record")}
            </Button>}
          </div>
          {error && <p role="alert" className="rounded-lg bg-destructive/10 p-3 text-sm text-destructive">{error}</p>}
          {tooMany && (
            <p role="status" className="rounded-lg border border-amber-500/50 bg-amber-500/10 p-3 text-sm">
              {t("articles.pieces.tooMany", { recorded: inStock.length, quantity, count: inStock.length - quantity })}
            </p>
          )}
          {inStock.length > 0 && (
            <ul className="grid grid-cols-1 gap-2">
              {inStock.map((piece) => row(piece, (
                <Button type="button" variant="outline" size="sm" aria-label={t("articles.pieces.goneLabel", { piece: pieceName(piece) })} onClick={() => setMoving(piece)}>
                  {t("articles.pieces.gone")}
                </Button>
              )))}
            </ul>
          )}
          {gone.length > 0 && (
            <details open={gone.some((piece) => piece.uuid === highlighted)}>
              <summary className="cursor-pointer text-sm font-medium">{t("articles.pieces.goneList", { count: gone.length })}</summary>
              <ul className="mt-2 grid grid-cols-1 gap-2">
                {gone.map((piece) => row(piece, (
                  <Button type="button" variant="outline" size="sm" aria-label={t("articles.pieces.backLabel", { piece: pieceName(piece) })} onClick={() => setMoving(piece)}>
                    <Undo2 /> {t("articles.pieces.back")}
                  </Button>
                )))}
              </ul>
            </details>
          )}
        </section>
      )}

      {recording !== null && (
        <RecordPiecesDialog
          article={article}
          quantity={quantity}
          state={state}
          {...recording}
          onBeforeFirst={onBeforeFirst}
          onChange={onChange}
          onClose={() => setRecording(null)}
        />
      )}
      {moving && (
        <MovePieceDialog piece={moving} quantity={quantity} recorded={inStock.length} onChange={onChange} onClose={() => setMoving(null)} />
      )}
      {editing && <EditPieceDialog piece={editing} onChange={onChange} onClose={() => setEditing(null)} />}
    </>
  )
}

type PieceDialogProps = { piece: Piece; onChange: (state: PiecesState) => void; onClose: () => void }

function PieceDialog({ title, description, submitLabel, children, onSubmit, onClose }: {
  title: string
  description: string
  submitLabel: string
  children?: ReactNode
  onSubmit: () => Promise<void>
  onClose: () => void
}) {
  const { t } = useTranslation()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError("")
    try {
      await onSubmit()
      onClose()
    } catch (reason) {
      setError(pieceErrorMessage(t, reason, t("articles.pieces.errors.save")))
      setBusy(false)
    }
  }

  // It stays open while it saves. The answer could close the dialog of another piece otherwise.
  const close = () => { if (!busy) onClose() }

  return (
    <Dialog open onOpenChange={(open) => { if (!open) close() }}>
      <DialogContent showCloseButton={false}>
        <form className="grid grid-cols-1 gap-4" onSubmit={submit}>
          <DialogHeader>
            <DialogTitle className="wrap-anywhere">{title}</DialogTitle>
            <DialogDescription>{description}</DialogDescription>
          </DialogHeader>
          {children}
          {error && <p role="alert" className="rounded-lg bg-destructive/10 p-3 text-sm text-destructive">{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={busy} onClick={close}>{t("articles.pieces.cancel")}</Button>
            <Button type="submit" disabled={busy}>{submitLabel}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** Marks a piece as gone or as back in stock, with or without changing the stock. */
function MovePieceDialog({ piece, quantity, recorded, onChange, onClose }: PieceDialogProps & { quantity: number; recorded: number }) {
  const { t } = useTranslation()
  const back = piece.gone_at !== null
  // More pieces than stock: this is the one that was missing, so the stock is right already.
  const [changeStock, setChangeStock] = useState(back || recorded <= quantity)
  // Without room for it, a piece can only come back together with the stock. An empty stock can't be lowered.
  const mustRaise = back && recorded >= quantity
  const stock = mustRaise || changeStock

  return (
    <PieceDialog
      title={t(back ? "articles.pieces.backTitle" : "articles.pieces.goneTitle", { piece: pieceName(piece) })}
      description={t(back ? "articles.pieces.backHint" : "articles.pieces.goneHint")}
      submitLabel={t(back ? "articles.pieces.back" : "articles.pieces.gone")}
      onSubmit={async () => onChange(await inventoryApi.movePiece(piece.uuid, back ? "back" : "gone", stock))}
      onClose={onClose}
    >
      {mustRaise ? (
        <p>{t("articles.pieces.stockRises", { quantity: Math.max(quantity, 0) + 1 })}</p>
      ) : (back || quantity > 0) && (
        <label className="flex items-start gap-2">
          <input type="checkbox" className="mt-0.5 size-4 shrink-0" checked={changeStock} onChange={(event) => setChangeStock(event.target.checked)} />
          {t(back ? "articles.pieces.raiseToo" : "articles.pieces.lowerToo", { quantity: back ? quantity + 1 : quantity - 1 })}
        </label>
      )}
    </PieceDialog>
  )
}

function EditPieceDialog({ piece, onChange, onClose }: PieceDialogProps) {
  const { t } = useTranslation()
  const [serialNumber, setSerialNumber] = useState(piece.serial_number)
  const [note, setNote] = useState(piece.note)

  return (
    <PieceDialog
      title={t("articles.pieces.edit", { piece: pieceName(piece) })}
      description={t("articles.pieces.editHint")}
      submitLabel={t("articles.pieces.save")}
      onSubmit={async () => onChange(await inventoryApi.updatePiece(piece.uuid, { serial_number: serialNumber.trim(), note: note.trim() }))}
      onClose={onClose}
    >
      <label className="grid gap-1.5 font-medium">
        {t("articles.pieces.serialNumber")}
        <Input value={serialNumber} maxLength={100} autoComplete="off" onChange={(event) => setSerialNumber(event.target.value)} />
      </label>
      <label className="grid gap-1.5 font-medium">
        {t("articles.pieces.note")}
        <Input value={note} maxLength={200} placeholder={t("articles.pieces.notePlaceholder")} onChange={(event) => setNote(event.target.value)} />
      </label>
    </PieceDialog>
  )
}
