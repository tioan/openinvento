import { useState } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import type { Piece } from "@/utils/api/inventory"
import { pieceName } from "@/utils/pieces"

type GonePiecesDialogProps = {
  /** The recorded pieces that are in stock. */
  pieces: Piece[]
  /** How many pieces the new quantity takes away. */
  count: number
  /** How many of the old quantity aren't recorded. */
  unrecorded: number
  /** The new quantity. */
  quantity: number
  onCancel: () => void
  onConfirm: (pieces: string[]) => void
}

/** Asks which pieces are gone when the quantity is lowered. The question can be skipped, the card asks again then. */
export function GonePiecesDialog({ pieces, count, unrecorded, quantity, onCancel, onConfirm }: GonePiecesDialogProps) {
  const { t } = useTranslation()
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const choices = [
    ...pieces.map((piece) => ({
      id: piece.uuid,
      name: pieceName(piece),
      note: piece.serial_number ? piece.note : "",
    })),
    ...Array.from({ length: Math.min(count, unrecorded) }, (_, index) => ({
      id: `unrecorded-${index}`,
      name: t("articles.pieces.unrecordedChoice"),
      note: "",
    })),
  ]

  function toggle(id: string) {
    setSelected((current) => {
      const next = new Set(current)
      if (next.has(id)) next.delete(id)
      // With a single piece, another choice replaces the first one.
      else if (count === 1) return new Set([id])
      else next.add(id)
      return next
    })
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onCancel() }}>
      <DialogContent showCloseButton={false} className="flex max-h-[90dvh] flex-col sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t("articles.pieces.whichGone", { count })}</DialogTitle>
          <DialogDescription>{t("articles.pieces.whichGoneHint", { quantity })}</DialogDescription>
        </DialogHeader>
        <ul className="min-h-0 divide-y overflow-y-auto rounded-lg border">
          {choices.map((choice) => (
            <li key={choice.id}>
              <label className="flex cursor-pointer items-start gap-3 p-3 has-disabled:cursor-default has-disabled:opacity-60">
                <input
                  type="checkbox"
                  className="mt-0.5 size-4 shrink-0"
                  checked={selected.has(choice.id)}
                  disabled={count > 1 && selected.size >= count && !selected.has(choice.id)}
                  onChange={() => toggle(choice.id)}
                />
                <span className="min-w-0 wrap-anywhere">
                  {choice.name}
                  {choice.note && <span className="block text-xs text-muted-foreground">{choice.note}</span>}
                </span>
              </label>
            </li>
          ))}
        </ul>
        <DialogFooter className="sm:flex-wrap">
          <Button type="button" variant="outline" onClick={onCancel}>{t("articles.pieces.cancel")}</Button>
          <Button type="button" variant="outline" onClick={() => onConfirm([])}>{t("articles.pieces.skip")}</Button>
          <Button
            type="button"
            disabled={selected.size !== count}
            onClick={() => onConfirm(pieces.map((piece) => piece.uuid).filter((uuid) => selected.has(uuid)))}
          >
            {t("articles.pieces.save")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
