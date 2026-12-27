import { useId, useRef, useState, type ChangeEvent } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import SwitchField from "@/components/visitor-requests/SwitchField"
import { getCategoryLabel } from "@/utils/i18n-labels"

import type { AreaChoice, FilterChoice, FilterChoices, ReleasedFilters } from "./filters"

type ChoiceListProps = {
  title: string
  hint?: string
  // depth: only for a tree, which is then shown below each other.
  choices: { uuid: string; label: string; count: number; depth?: number }[]
  chosen: string[]
  disabled: boolean
  onChange: (chosen: string[]) => void
}

/** How deep in the tree each listed area is. Parents come before their children. */
function depths(areas: AreaChoice[]) {
  const depth = new Map<string, number>()
  for (const { uuid, parent } of areas) depth.set(uuid, parent !== null && depth.has(parent) ? (depth.get(parent) ?? 0) + 1 : 0)
  return depth
}

/** Names with a checkbox. Shift and a click gives everything since the last click the same state. */
function ChoiceList({ title, hint, choices, chosen, disabled, onChange }: ChoiceListProps) {
  const { t } = useTranslation()
  const last = useRef<number | null>(null)

  function change(index: number, event: ChangeEvent<HTMLInputElement>) {
    // React reports the click of a checkbox as its change.
    const extend = (event.nativeEvent as MouseEvent).shiftKey && last.current !== null
    const from = extend ? last.current! : index
    const range = choices.slice(Math.min(from, index), Math.max(from, index) + 1).map(({ uuid }) => uuid)
    last.current = index
    const others = chosen.filter((uuid) => !range.includes(uuid))
    onChange(event.target.checked ? [...others, ...range] : others)
  }

  if (choices.length === 0) return null
  return (
    <fieldset className="grid min-w-0 gap-2" disabled={disabled}>
      <legend className="mb-1.5 font-medium">{title}</legend>
      {hint && <p className="text-muted-foreground">{hint}</p>}
      <div className={`grid max-h-64 gap-x-4 gap-y-1 overflow-y-auto rounded-lg border p-2 ${choices.some(({ depth }) => depth !== undefined) ? "" : "sm:grid-cols-2"}`}>
        {choices.map(({ uuid, label, count, depth }, index) => (
          // Otherwise, Shift and a click would select the text.
          <label key={uuid} className="flex min-w-0 items-center gap-2 py-0.5 select-none" style={depth ? { paddingInlineStart: `${depth * 1.5}rem` } : undefined}>
            <input type="checkbox" className="size-4 shrink-0" checked={chosen.includes(uuid)} onChange={(event) => change(index, event)} />
            <span className="min-w-0 break-words">{label} <span className="text-muted-foreground">({count})</span></span>
          </label>
        ))}
      </div>
      <div className="flex flex-wrap gap-2">
        <Button type="button" size="sm" variant="outline" aria-label={t("filteredList.allOf", { name: title })} onClick={() => onChange(choices.map(({ uuid }) => uuid))}>{t("filteredList.selectAll")}</Button>
        <Button type="button" size="sm" variant="outline" aria-label={t("filteredList.noneOf", { name: title })} onClick={() => onChange([])}>{t("filteredList.selectNone")}</Button>
      </div>
    </fieldset>
  )
}

type Props = {
  settings: ReleasedFilters
  choices: FilterChoices
  // What everyone with the link will see.
  hint: string
  // How many manufacturers there are.
  manufacturerHint: string
  busy: boolean
  onSave: (changes: ReleasedFilters) => void
}

const sameSet = (one: string[], other: string[]) => one.length === other.length && one.every((uuid) => other.includes(uuid))

/** The owner of the page chooses what visitors can filter by. Nothing is public before it is saved. */
export default function FilterSettings({ settings, choices, hint, manufacturerHint, busy, onSave }: Props) {
  const { t } = useTranslation()
  const id = useId()
  const [manufacturer, setManufacturer] = useState(settings.show_manufacturer)
  const [categories, setCategories] = useState(settings.public_categories)
  const [tags, setTags] = useState(settings.public_tags)
  const [areas, setAreas] = useState(settings.public_areas)
  // Someone may have deleted one in the meantime.
  const existing = (chosen: string[], all: FilterChoice[]) => chosen.filter((uuid) => all.some((choice) => choice.uuid === uuid))
  const changes = {
    show_manufacturer: manufacturer,
    public_categories: existing(categories, choices.categories),
    public_tags: existing(tags, choices.tags),
    public_areas: existing(areas, choices.areas),
  }
  const unchanged = manufacturer === settings.show_manufacturer
    && sameSet(changes.public_categories, settings.public_categories) && sameSet(changes.public_tags, settings.public_tags)
    && sameSet(changes.public_areas, settings.public_areas)
  const depth = depths(choices.areas)

  return (
    <form className="grid gap-3" aria-labelledby={id} onSubmit={(event) => { event.preventDefault(); onSave(changes) }}>
      <div>
        <h3 id={id} className="font-medium">{t("filteredList.title")}</h3>
        <p className="text-muted-foreground">{hint} <span className="pointer-coarse:hidden">{t("filteredList.rangeHint")}</span></p>
      </div>
      <SwitchField label={t("filteredList.manufacturer")} checked={manufacturer} disabled={busy} onChange={setManufacturer}>
        {manufacturerHint}
      </SwitchField>
      <ChoiceList
        title={t("filteredList.areas")} hint={t("filteredList.areasHint")} chosen={areas} disabled={busy} onChange={setAreas}
        choices={choices.areas.map((choice) => ({ ...choice, label: choice.name, depth: depth.get(choice.uuid) ?? 0 }))}
      />
      <ChoiceList
        title={t("filteredList.types")} chosen={categories} disabled={busy} onChange={setCategories}
        choices={choices.categories.map((choice) => ({ ...choice, label: getCategoryLabel(choice.name) }))}
      />
      <ChoiceList
        title={t("filteredList.tag")} chosen={tags} disabled={busy} onChange={setTags}
        choices={choices.tags.map((choice) => ({ ...choice, label: choice.name }))}
      />
      <Button type="submit" variant="outline" className="justify-self-start" disabled={busy || unchanged}>{t("filteredList.save")}</Button>
    </form>
  )
}
