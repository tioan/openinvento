import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { NoteText } from "@/components/notes"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"

import { salesErrorMessage, type NewHold, type Stock, type TextGroup } from "./api"

type Props = {
  offer: Stock
  group?: TextGroup
  // Shown where it isn't clear what it is about.
  name?: string
  // What the members wrote down about the offer.
  internalNote?: string
  hold: (data: NewHold) => Promise<unknown>
  onHeld: () => void
  onClose: () => void
}

/** Keeps pieces or kits for a buyer, so nobody else gets them. */
export default function HoldDialog({ offer, group = "sales", name, internalNote = "", hold, onHeld, onClose }: Props) {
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
      await hold({ quantity: Number(quantity), note: note.trim() })
      onHeld()
    } catch (err) {
      setError(salesErrorMessage(err, t, "sales.errors.save", group))
      setSaving(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !saving) onClose() }}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto">
        <form className="grid gap-4" onSubmit={handleSubmit}>
          <DialogHeader>
            <DialogTitle>{name ? t(`${group}.holdTitle`, { name }) : t(`${group}.hold`)}</DialogTitle>
            <DialogDescription>{t(`${group}.holdHint`)}</DialogDescription>
          </DialogHeader>
          <NoteText kind="internal" text={internalNote} />
          <label className="grid gap-1.5">
            {t(`${group}.stock`)}
            <Input type="number" min={1} max={offer.unheld_pieces} step={1} required value={quantity} disabled={saving} onChange={(event) => setQuantity(event.target.value)} />
          </label>
          <label className="grid gap-1.5">
            {t("sales.holdNote")}
            <Input maxLength={200} value={note} disabled={saving} placeholder={t("sales.holdNotePlaceholder")} onChange={(event) => setNote(event.target.value)} />
            <span className="text-muted-foreground">{t("sales.holdNoteHint")}</span>
          </label>
          {error && <p role="alert" className="text-destructive">{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={saving} onClick={onClose}>{t("sales.cancel")}</Button>
            <Button type="submit" disabled={saving}>{saving ? t("sales.saving") : t(`${group}.hold`)}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
