import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"

import { salesApi, salesErrorMessage, unheldPieces, type Offer } from "./api"

type Props = {
  entryUuid: string
  offer: Offer
  // Shown where it isn't clear which article it is.
  name?: string
  onHeld: () => void
  onClose: () => void
}

/** Keeps pieces for a buyer, so nobody else gets them. */
export default function HoldDialog({ entryUuid, offer, name, onHeld, onClose }: Props) {
  const { t } = useTranslation()
  const [quantity, setQuantity] = useState("1")
  const [note, setNote] = useState("")
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSaving(true)
    setError("")
    try {
      await salesApi.hold(entryUuid, { quantity: Number(quantity), note: note.trim() })
      onHeld()
    } catch (err) {
      setError(salesErrorMessage(err, t, "sales.errors.save"))
      setSaving(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !saving) onClose() }}>
      <DialogContent>
        <form className="grid gap-4" onSubmit={handleSubmit}>
          <DialogHeader>
            <DialogTitle>{name ? t("sales.holdTitle", { name }) : t("sales.hold")}</DialogTitle>
            <DialogDescription>{t("sales.holdHint")}</DialogDescription>
          </DialogHeader>
          <label className="grid gap-1.5">
            {t("sales.stock")}
            <Input type="number" min={1} max={unheldPieces(offer)} step={1} required value={quantity} disabled={saving} onChange={(event) => setQuantity(event.target.value)} />
          </label>
          <label className="grid gap-1.5">
            {t("sales.holdNote")}
            <Input maxLength={200} value={note} disabled={saving} placeholder={t("sales.holdNotePlaceholder")} onChange={(event) => setNote(event.target.value)} />
            <span className="text-muted-foreground">{t("sales.holdNoteHint")}</span>
          </label>
          {error && <p role="alert" className="text-destructive">{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={saving} onClick={onClose}>{t("sales.cancel")}</Button>
            <Button type="submit" disabled={saving}>{saving ? t("sales.saving") : t("sales.hold")}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
