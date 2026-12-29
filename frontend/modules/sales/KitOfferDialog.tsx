import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { NoteField } from "@/components/notes"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"

import { salesApi, salesErrorMessage, type ListedKit } from "./api"
import PriceFields from "./PriceFields"
import { kitContents, toPriceDraft, toPriceInput } from "./prices"

type Props = { kit: ListedKit; inventory: string; currency: string; onSaved: () => void; onClose: () => void }

/** Offers a kit as a whole, or changes its offer. */
export default function KitOfferDialog({ kit, inventory, currency, onSaved, onClose }: Props) {
  const { t } = useTranslation()
  const [draft, setDraft] = useState(() => toPriceDraft(kit.offer, currency))
  const [note, setNote] = useState(kit.offer?.note ?? "")
  const [internalNote, setInternalNote] = useState(kit.offer?.internal_note ?? "")
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSaving(true)
    setError("")
    try {
      if (draft.kind === "price" && draft.currency !== currency) await salesApi.changeSettings(inventory, { currency: draft.currency })
      await salesApi.offerKit(kit.id, { ...toPriceInput(draft), note: note.trim(), internal_note: internalNote.trim() })
      onSaved()
    } catch (err) {
      setError(salesErrorMessage(err, t, "sales.errors.save", "sales.kits"))
      setSaving(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !saving) onClose() }}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto">
        <form className="grid gap-4" onSubmit={handleSubmit}>
          <DialogHeader>
            <DialogTitle>{t(kit.offer && !kit.offer.ended_at ? "sales.kits.editTitle" : "sales.kits.offerTitle", { name: kit.name })}</DialogTitle>
            <DialogDescription>{t("sales.kits.contents", { items: kitContents(kit.items) })}</DialogDescription>
          </DialogHeader>
          <PriceFields group="sales.kits" draft={draft} currency={currency} disabled={saving} onChange={(changes) => setDraft((previous) => ({ ...previous, ...changes }))} />
          <NoteField kind="visitors" className="font-medium" value={note} disabled={saving} preview={false} placeholder={t("sales.notePlaceholder")} onChange={setNote} />
          <NoteField kind="internal" className="font-medium" value={internalNote} disabled={saving} preview={false} placeholder={t("sales.internalNotePlaceholder")} onChange={setInternalNote} />
          {error && <p role="alert" className="text-destructive">{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={saving} onClick={onClose}>{t("sales.cancel")}</Button>
            <Button type="submit" disabled={saving}>{saving ? t("sales.saving") : t("sales.save")}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
