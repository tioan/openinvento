import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { ArrowDownIcon, ArrowUpIcon, PlusIcon, XIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import type { Article, ArticleCategory, Box } from "@/utils/api/inventory"
import { getCategoryLabel } from "@/utils/i18n-labels"

import type { Checklist, ChecklistItem, ChecklistKind, ChecklistPayload, ChecklistPlace } from "./api"
import { generalItems } from "./checklists"
import LoanItemSelector from "./LoanItemSelector"

const MAX_ITEMS = 30
const PLACES = ["inventory", "category", "entry"] as const

type Row = Omit<ChecklistItem, "id"> & { key: number }

type ChecklistFormProps = {
  kind: ChecklistKind
  // Null for a new list.
  checklist: Checklist | null
  // All lists of the inventory: what is still free, and what add_general adds.
  lists: Checklist[]
  inventory: string
  categories: ArticleCategory[]
  articles: Article[]
  boxes: Box[]
  saving: boolean
  onSave: (payload: ChecklistPayload, place: ChecklistPlace | null) => void
  onCancel: () => void
}

/** Where a checklist applies and its items. */
export default function ChecklistForm({ kind, checklist, lists, inventory, categories, articles, boxes, saving, onSave, onCancel }: ChecklistFormProps) {
  const { t } = useTranslation()
  const sameKind = lists.filter((list) => list.kind === kind)
  const hasInventoryList = sameKind.some((list) => list.inventory !== null)
  const [place, setPlace] = useState<(typeof PLACES)[number]>(() => {
    if (checklist) return checklist.entry ? "entry" : checklist.category ? "category" : "inventory"
    return hasInventoryList ? "category" : "inventory"
  })
  const [category, setCategory] = useState(checklist?.category ?? "")
  const [itemId, setItemId] = useState("")
  const [addGeneral, setAddGeneral] = useState(checklist?.add_general ?? false)
  const [rows, setRows] = useState<Row[]>(() => checklist?.items.map(({ id, ...item }) => ({ ...item, key: id })) ?? [])
  const [nextKey, setNextKey] = useState(-1)

  const entry = checklist?.entry ?? itemId.split(":")[1] ?? ""
  const entryCategory = [...articles, ...boxes].find((item) => item.uuid === entry)?.category ?? null
  // Without an own list, a category uses the one of the inventory, an entry the one of its category.
  const added = place === "inventory" || !addGeneral ? [] : generalItems(lists, kind, place === "entry" ? entryCategory : null)
  const isFree = (item: { uuid: string }) => !sameKind.some((list) => list.entry === item.uuid)
  const isChosen = checklist !== null || place === "inventory" || (place === "category" ? category !== "" : entry !== "")

  function addRow() {
    setRows((current) => [...current, { key: nextKey, text: "", required: kind === "lend", blocks_lending: false }])
    setNextKey((key) => key - 1)
  }

  function change(key: number, values: Partial<Row>) {
    setRows((current) => current.map((row) => row.key === key ? { ...row, ...values } : row))
  }

  function move(index: number, by: number) {
    setRows((current) => {
      const next = [...current]
      next.splice(index + by, 0, ...next.splice(index, 1))
      return next
    })
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const items = rows.map(({ text, required, blocks_lending }) => ({ text: text.trim(), required, blocks_lending }))
    const target: ChecklistPlace = place === "inventory" ? { inventory } : place === "category" ? { category } : { entry }
    onSave({ add_general: place !== "inventory" && addGeneral, items }, checklist ? null : target)
  }

  return (
    <form className="grid gap-4 rounded-xl border bg-card p-5 text-sm" onSubmit={handleSubmit}>
      {!checklist && (
        <>
          <div className="grid gap-1.5" role="group" aria-label={t("loans.checklists.place.label")}>
            <span>{t("loans.checklists.place.label")}</span>
            <div className="flex flex-wrap gap-2">
              {PLACES.map((value) => (
                <Button key={value} type="button" variant={place === value ? "default" : "outline"} aria-pressed={place === value} disabled={value === "inventory" && hasInventoryList} onClick={() => setPlace(value)}>
                  {t(`loans.checklists.place.${value}`)}
                </Button>
              ))}
            </div>
          </div>
          {place === "category" && (
            <Select value={category} onValueChange={(value) => setCategory(value as string)} items={categories.map((item) => ({ value: item.uuid, label: getCategoryLabel(item.name) }))}>
              <SelectTrigger className="w-full" aria-label={t("loans.checklists.place.category")}><SelectValue placeholder={t("loans.checklists.place.chooseCategory")} /></SelectTrigger>
              <SelectContent>
                {categories.filter((item) => !sameKind.some((list) => list.category === item.uuid)).map((item) => (
                  <SelectItem key={item.uuid} value={item.uuid}>{getCategoryLabel(item.name)}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}
          {place === "entry" && <LoanItemSelector articles={articles.filter(isFree)} boxes={boxes.filter(isFree)} value={itemId} onValueChange={setItemId} />}
        </>
      )}

      {place !== "inventory" && (
        <div className="grid gap-2">
          <label className="flex items-start justify-between gap-4">
            <span>
              <span className="block font-medium">{t("loans.checklists.addGeneral")}</span>
              <span className="block text-muted-foreground">{t("loans.checklists.addGeneralHint")}</span>
            </span>
            <Switch checked={addGeneral} onCheckedChange={(checked: boolean) => setAddGeneral(checked)} />
          </label>
          {addGeneral && isChosen && (
            <p className="break-words text-muted-foreground">
              {added.length > 0 ? t("loans.checklists.added", { items: added.map((item) => item.text).join(" · ") }) : t("loans.checklists.nothingAdded")}
            </p>
          )}
        </div>
      )}

      <div className="grid gap-2">
        <span className="font-medium">{t("loans.checklists.items")}</span>
        <p className="text-muted-foreground">{t(`loans.checklists.requiredHint.${kind}`)}</p>
        {rows.length === 0 && place !== "inventory" && !addGeneral && <p className="text-muted-foreground">{t("loans.checklists.emptyTurnsOff")}</p>}
        <ol className="grid gap-3">
          {rows.map((row, index) => (
            <li key={row.key} className="grid gap-2 rounded-lg border p-3">
              <div className="flex items-center gap-1">
                <Input value={row.text} maxLength={200} required autoFocus={row.key < 0} aria-label={t("loans.checklists.itemText", { number: index + 1 })} onChange={(event) => change(row.key, { text: event.target.value })} />
                <Button type="button" variant="ghost" size="icon" disabled={index === 0} aria-label={t("loans.checklists.moveUp", { number: index + 1 })} onClick={() => move(index, -1)}><ArrowUpIcon /></Button>
                <Button type="button" variant="ghost" size="icon" disabled={index === rows.length - 1} aria-label={t("loans.checklists.moveDown", { number: index + 1 })} onClick={() => move(index, 1)}><ArrowDownIcon /></Button>
                <Button type="button" variant="ghost" size="icon" aria-label={t("loans.checklists.removeItem", { number: index + 1 })} onClick={() => setRows((current) => current.filter((other) => other.key !== row.key))}><XIcon /></Button>
              </div>
              <label className="flex items-center gap-2">
                <Switch checked={row.required} onCheckedChange={(required: boolean) => change(row.key, { required })} />
                {t("loans.checklists.required")}
              </label>
              {kind === "return" && (
                <label className="flex items-center gap-2">
                  <Switch checked={row.blocks_lending} onCheckedChange={(blocks_lending: boolean) => change(row.key, { blocks_lending })} />
                  {t("loans.checklists.blocksLending")}
                </label>
              )}
            </li>
          ))}
        </ol>
        <div><Button type="button" variant="outline" disabled={rows.length >= MAX_ITEMS} onClick={addRow}><PlusIcon />{t("loans.checklists.addItem")}</Button></div>
      </div>

      <div className="flex flex-wrap gap-2">
        <Button type="submit" disabled={saving || !isChosen || (place === "inventory" && rows.length === 0) || rows.some((row) => !row.text.trim())}>{t(saving ? "loans.saving" : "loans.checklists.save")}</Button>
        <Button type="button" variant="outline" disabled={saving} onClick={onCancel}>{t("actions.cancel")}</Button>
      </div>
    </form>
  )
}
