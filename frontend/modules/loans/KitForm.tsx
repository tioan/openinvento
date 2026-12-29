import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { NoteField } from "@/components/notes"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import type { Article, Box } from "@/utils/api/inventory"

import type { ItemLine, Kit, KitPayload } from "./api"
import ItemLines from "./ItemLines"

type KitFormProps = {
  // Null for a new kit.
  kit: Kit | null
  articles: Article[]
  boxes: Box[]
  // Whether the user may change what visitors see.
  canPublish: boolean
  saving: boolean
  onSave: (kit: KitPayload) => void
  onCancel: () => void
}

/** Name, items and notes of a kit. */
export default function KitForm({ kit, articles, boxes, canPublish, saving, onSave, onCancel }: KitFormProps) {
  const { t } = useTranslation()
  const [name, setName] = useState(kit?.name ?? "")
  const [items, setItems] = useState<ItemLine[]>(kit?.items ?? [])
  const [publicNote, setPublicNote] = useState(kit?.public_note ?? "")
  const [internalNote, setInternalNote] = useState(kit?.internal_note ?? "")

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    onSave({
      name: name.trim(),
      items: items.map(({ entry, quantity }) => ({ entry, quantity })),
      ...(canPublish && { public_note: publicNote.trim() }),
      internal_note: internalNote.trim(),
    })
  }

  return (
    <form className="grid gap-4 rounded-xl border bg-card p-5" onSubmit={handleSubmit}>
      <label className="grid gap-1.5 text-sm">
        {t("loans.kits.name")}
        <Input value={name} maxLength={100} onChange={(event) => setName(event.target.value)} required autoFocus />
      </label>
      <div className="grid gap-2 text-sm">
        <span>{t("loans.kits.items")}</span>
        {items.length === 0 && <p className="text-muted-foreground">{t("loans.kits.noItems")}</p>}
        <ItemLines lines={items} articles={articles} boxes={boxes} onChange={setItems} />
      </div>
      <NoteField kind="visitors" className="text-sm" value={publicNote} locked={!canPublish} placeholder={t("loans.lendingNotes.visitorsPlaceholder")} onChange={setPublicNote} />
      <NoteField kind="internal" className="text-sm" value={internalNote} placeholder={t("loans.lendingNotes.internalPlaceholder")} onChange={setInternalNote} />
      <div className="flex flex-wrap gap-2">
        <Button type="submit" disabled={saving || !name.trim() || items.length === 0}>{t(saving ? "loans.saving" : "loans.kits.save")}</Button>
        <Button type="button" variant="outline" onClick={onCancel}>{t("actions.cancel")}</Button>
      </div>
    </form>
  )
}
