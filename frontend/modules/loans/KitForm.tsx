import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { XIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import type { Article, Box } from "@/utils/api/inventory"

import type { Kit, KitItem, KitPayload } from "./api"
import LoanItemSelector from "./LoanItemSelector"

type KitFormProps = {
  // Null for a new kit.
  kit: Kit | null
  articles: Article[]
  boxes: Box[]
  saving: boolean
  onSave: (kit: KitPayload) => void
  onCancel: () => void
}

/** Name and items of a kit. */
export default function KitForm({ kit, articles, boxes, saving, onSave, onCancel }: KitFormProps) {
  const { t } = useTranslation()
  const [name, setName] = useState(kit?.name ?? "")
  const [items, setItems] = useState<KitItem[]>(kit?.items ?? [])
  const isFree = (entry: { uuid: string }) => !items.some((item) => item.entry === entry.uuid)

  function add(value: string) {
    const [type, uuid] = value.split(":")
    const entry = [...articles, ...boxes].find((candidate) => candidate.uuid === uuid)
    if (entry) setItems((current) => [...current, { entry: uuid, entry_name: entry.name, entry_type: type as KitItem["entry_type"], quantity: 1 }])
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    onSave({ name: name.trim(), items: items.map(({ entry, quantity }) => ({ entry, quantity })) })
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
        {items.map((item) => (
          <div key={item.entry} className="flex items-center gap-2">
            <span className="min-w-0 flex-1 break-words">{item.entry_name}</span>
            {item.entry_type === "article" && (
              <Input
                type="number"
                min={1}
                className="w-20"
                aria-label={t("loans.kits.quantityOf", { name: item.entry_name })}
                value={item.quantity}
                onChange={(event) => {
                  const quantity = Math.max(1, Number(event.target.value))
                  setItems((current) => current.map((other) => other.entry === item.entry ? { ...other, quantity } : other))
                }}
              />
            )}
            <Button type="button" variant="ghost" size="icon" aria-label={t("loans.kits.remove", { name: item.entry_name })} onClick={() => setItems((current) => current.filter((other) => other.entry !== item.entry))}><XIcon /></Button>
          </div>
        ))}
      </div>
      {/* A new selector after every choice, so it is empty for the next item. */}
      <LoanItemSelector key={items.length} articles={articles.filter(isFree)} boxes={boxes.filter(isFree)} value="" onValueChange={add} />
      <div className="flex flex-wrap gap-2">
        <Button type="submit" disabled={saving || !name.trim() || items.length === 0}>{t(saving ? "loans.saving" : "loans.kits.save")}</Button>
        <Button type="button" variant="outline" onClick={onCancel}>{t("actions.cancel")}</Button>
      </div>
    </form>
  )
}
