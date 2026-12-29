import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"

import { purchasesApi, purchasesErrorMessage, type Purchase, type PurchaseLine } from "./api"
import { NOTHING_TYPED, notAddedYet, toNewPieces, type PieceDraft } from "./drafts"
import PiecesEditor from "./PiecesEditor"
import { dialogClass, errorClass } from "./styles"
import { useArticleDetails } from "./useArticleDetails"

type Props = { line: PurchaseLine & { entry: string }; onLinked: (purchase: Purchase) => void; onClose: () => void }

/** Says later which pieces were bought with a line. */
export default function LinkPiecesDialog({ line, onLinked, onClose }: Props) {
  const { t } = useTranslation()
  const { details, failed } = useArticleDetails(line.entry)
  const [pieces, setPieces] = useState<PieceDraft[]>([])
  const [typed, setTyped] = useState(NOTHING_TYPED)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const max = line.quantity - line.pieces.length
  const notAdded = notAddedYet(typed, pieces, max)
  const linked = new Set(line.pieces.map(({ piece }) => piece))

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (notAdded) {
      setError(t("purchases.errors.pieceNotAdded", { typed: notAdded }))
      return
    }
    setBusy(true)
    setError("")
    try {
      onLinked(await purchasesApi.linkPieces(line.id, toNewPieces(pieces)))
    } catch (err) {
      setError(purchasesErrorMessage(err, t, "purchases.errors.save"))
      setBusy(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose() }} disablePointerDismissal>
      <DialogContent className={`${dialogClass} sm:max-w-lg`}>
        <form className="grid min-w-0 gap-4" onSubmit={handleSubmit}>
          <DialogHeader>
            <DialogTitle className="break-words">{t("purchases.pieces.ofArticle", { name: line.entry_name })}</DialogTitle>
            <DialogDescription>{t("purchases.pieces.linkHint")}</DialogDescription>
          </DialogHeader>
          {details ? (
            <fieldset className="min-w-0" disabled={busy}>
              <PiecesEditor
                kind="document" pieces={pieces} max={max} fieldNumber={details.field_serial_number ?? null} typed={typed}
                recorded={(details.pieces ?? []).filter(({ uuid }) => !linked.has(uuid))} onChange={(next) => { setPieces(next); setError("") }} onType={(next) => { setTyped(next); setError("") }}
              />
            </fieldset>
          ) : failed
            ? <p role="alert" className={errorClass}>{t("purchases.pieces.loadError")}</p>
            : <p className="text-muted-foreground">{t("purchases.pieces.loading")}</p>}
          {error && <p role="alert" className={errorClass}>{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={busy} onClick={onClose}>{t("purchases.cancel")}</Button>
            <Button type="submit" disabled={busy || (pieces.length === 0 && !notAdded)}>{busy ? t("purchases.saving") : t("purchases.save")}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
