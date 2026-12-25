import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { CalendarClockIcon, XIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { pieceName } from "@/utils/pieces"

import { purchasesApi, purchasesErrorMessage, type LinePiece, type Purchase, type PurchaseLine } from "./api"
import { errorClass } from "./styles"
import { warrantyText } from "./warranty"

type Props = { line: PurchaseLine; canRecord: boolean; onChanged: (purchase: Purchase) => void }

/** The pieces that were bought with a line, with a warranty of their own if it differs. */
export default function LinePieces({ line, canRecord, onChanged }: Props) {
  const { t, i18n } = useTranslation()
  const [editing, setEditing] = useState<LinePiece | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  if (line.pieces.length === 0) return null

  async function unlink(piece: LinePiece) {
    if (!window.confirm(t("purchases.pieces.unlinkConfirm", { piece: pieceName(piece) }))) return
    setBusy(true)
    setError("")
    try {
      onChanged(await purchasesApi.unlinkPiece(piece.id))
    } catch (err) {
      setError(purchasesErrorMessage(err, t, "purchases.errors.save"))
    }
    setBusy(false)
  }

  return (
    <div className="grid basis-full gap-2">
      <ul className="grid gap-1 border-l-2 pl-3" aria-label={t("purchases.pieces.ofArticle", { name: line.entry_name })}>
        {line.pieces.map((piece) => {
          const facts = [
            piece.serial_number && piece.note,
            piece.returned !== null ? t("purchases.pieces.returned") : piece.gone && t("articles.pieces.noLongerInStock"),
            piece.warranty_until && warrantyText(t, piece.warranty_until, i18n.language),
          ].filter(Boolean)
          return (
            <li key={piece.id} className="flex items-start justify-between gap-2">
              <div className="min-w-0 wrap-anywhere">
                <p>{pieceName(piece)}</p>
                {facts.length > 0 && <p className="text-muted-foreground">{facts.join(" · ")}</p>}
              </div>
              {canRecord && (
                <div className="flex shrink-0">
                  <Button type="button" variant="ghost" size="icon-sm" disabled={busy} aria-label={t("purchases.warranty.of", { piece: pieceName(piece) })} onClick={() => setEditing(piece)}><CalendarClockIcon /></Button>
                  {piece.returned === null && (
                    <Button type="button" variant="ghost" size="icon-sm" disabled={busy} aria-label={t("purchases.pieces.unlink", { piece: pieceName(piece) })} onClick={() => void unlink(piece)}><XIcon /></Button>
                  )}
                </div>
              )}
            </li>
          )
        })}
      </ul>
      {error && <p role="alert" className={errorClass}>{error}</p>}
      {editing && (
        <PieceWarrantyDialog
          piece={editing} lineWarranty={line.warranty_until} onClose={() => setEditing(null)}
          onSaved={(purchase) => { onChanged(purchase); setEditing(null) }}
        />
      )}
    </div>
  )
}

type DialogProps = { piece: LinePiece; lineWarranty: string | null; onSaved: (purchase: Purchase) => void; onClose: () => void }

function PieceWarrantyDialog({ piece, lineWarranty, onSaved, onClose }: DialogProps) {
  const { t, i18n } = useTranslation()
  const [until, setUntil] = useState(piece.warranty_until ?? "")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError("")
    try {
      onSaved(await purchasesApi.changeWarranty(piece.id, until || null))
    } catch (err) {
      setError(purchasesErrorMessage(err, t, "purchases.errors.save"))
      setBusy(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose() }}>
      <DialogContent className="sm:max-w-md">
        <form className="grid min-w-0 gap-4" onSubmit={handleSubmit}>
          <DialogHeader>
            <DialogTitle className="wrap-anywhere">{t("purchases.warranty.of", { piece: pieceName(piece) })}</DialogTitle>
            <DialogDescription>
              {t("purchases.warranty.ownHint")} {lineWarranty && warrantyText(t, lineWarranty, i18n.language)}
            </DialogDescription>
          </DialogHeader>
          <label className="grid gap-1.5 font-medium">
            {t("purchases.warranty.lastDay")}
            <Input type="date" value={until} disabled={busy} onChange={(event) => setUntil(event.target.value)} />
          </label>
          {error && <p role="alert" className={errorClass}>{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={busy} onClick={onClose}>{t("purchases.cancel")}</Button>
            <Button type="submit" disabled={busy}>{busy ? t("purchases.saving") : t("purchases.save")}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
