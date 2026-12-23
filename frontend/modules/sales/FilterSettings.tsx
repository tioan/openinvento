import { useRef, useState, type ChangeEvent } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import SwitchField from "@/components/visitor-requests/SwitchField"
import { getCategoryLabel } from "@/utils/i18n-labels"

import type { FilterChoice, SalesSettings } from "./api"

type ChoiceListProps = {
  title: string
  choices: { uuid: string; label: string; offers: number }[]
  chosen: string[]
  disabled: boolean
  onChange: (chosen: string[]) => void
}

/** Names with a checkbox. Shift and a click gives everything since the last click the same state. */
function ChoiceList({ title, choices, chosen, disabled, onChange }: ChoiceListProps) {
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
      <div className="grid max-h-64 gap-x-4 gap-y-1 overflow-y-auto rounded-lg border p-2 sm:grid-cols-2">
        {choices.map(({ uuid, label, offers }, index) => (
          // Otherwise, Shift and a click would select the text.
          <label key={uuid} className="flex min-w-0 items-center gap-2 py-0.5 select-none">
            <input type="checkbox" className="size-4 shrink-0" checked={chosen.includes(uuid)} onChange={(event) => change(index, event)} />
            <span className="min-w-0 break-words">{label} <span className="text-muted-foreground">({offers})</span></span>
          </label>
        ))}
      </div>
      <div className="flex flex-wrap gap-2">
        <Button type="button" size="sm" variant="outline" aria-label={t("sales.filters.allOf", { name: title })} onClick={() => onChange(choices.map(({ uuid }) => uuid))}>{t("sales.filters.selectAll")}</Button>
        <Button type="button" size="sm" variant="outline" aria-label={t("sales.filters.noneOf", { name: title })} onClick={() => onChange([])}>{t("sales.filters.selectNone")}</Button>
      </div>
    </fieldset>
  )
}

type Props = {
  settings: SalesSettings
  choices: NonNullable<SalesSettings["filter_choices"]>
  busy: boolean
  onSave: (changes: Pick<SalesSettings, "show_manufacturer" | "public_categories" | "public_tags">) => void
}

const sameSet = (one: string[], other: string[]) => one.length === other.length && one.every((uuid) => other.includes(uuid))

/** The owner of the page chooses what visitors can filter by. Nothing is public before it is saved. */
export default function FilterSettings({ settings, choices, busy, onSave }: Props) {
  const { t } = useTranslation()
  const [manufacturer, setManufacturer] = useState(settings.show_manufacturer)
  const [categories, setCategories] = useState(settings.public_categories)
  const [tags, setTags] = useState(settings.public_tags)
  // Someone may have deleted one in the meantime.
  const existing = (chosen: string[], all: FilterChoice[]) => chosen.filter((uuid) => all.some((choice) => choice.uuid === uuid))
  const changes = {
    show_manufacturer: manufacturer,
    public_categories: existing(categories, choices.categories),
    public_tags: existing(tags, choices.tags),
  }
  const unchanged = manufacturer === settings.show_manufacturer
    && sameSet(changes.public_categories, settings.public_categories) && sameSet(changes.public_tags, settings.public_tags)

  return (
    <form className="grid gap-3" aria-labelledby="sales-filters" onSubmit={(event) => { event.preventDefault(); onSave(changes) }}>
      <div>
        <h3 id="sales-filters" className="font-medium">{t("sales.filters.title")}</h3>
        <p className="text-muted-foreground">{t("sales.filters.hint")} <span className="pointer-coarse:hidden">{t("sales.filters.rangeHint")}</span></p>
      </div>
      <SwitchField label={t("sales.filters.manufacturer")} checked={manufacturer} disabled={busy} onChange={setManufacturer}>
        {t("sales.filters.manufacturerHint", { count: choices.manufacturers })}
      </SwitchField>
      <ChoiceList
        title={t("sales.filters.types")} chosen={categories} disabled={busy} onChange={setCategories}
        choices={choices.categories.map((choice) => ({ ...choice, label: getCategoryLabel(choice.name) }))}
      />
      <ChoiceList
        title={t("sales.filters.tag")} chosen={tags} disabled={busy} onChange={setTags}
        choices={choices.tags.map((choice) => ({ ...choice, label: choice.name }))}
      />
      <Button type="submit" variant="outline" className="justify-self-start" disabled={busy || unchanged}>{t("sales.filters.save")}</Button>
    </form>
  )
}
