import { useId, useState, type ReactNode } from "react"
import { useTranslation } from "react-i18next"
import { XIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { useSearchFilters } from "@/hooks/use-search-filters"
import type { Inventory, SearchChoice } from "@/utils/api/inventory"
import { getAreaOptions } from "@/utils/areas"
import { removeMoreFilters, moreFilters } from "@/utils/entry-search"
import { getCategoryLabel, getFieldLabel } from "@/utils/i18n-labels"

type Props = {
  // The address of the search page, which has what was chosen.
  params: URLSearchParams
  // A uuid or "all".
  inventory: string
  inventories: Inventory[]
  types: SearchChoice[]
  statuses: SearchChoice[]
  onChange: (update: (params: URLSearchParams) => void) => void
}

// Something with a range or choices of its own, which is added when it is needed: a field, or a date or the quantity.
type RangeFilter = {
  // Its parameters start with this name.
  param: string
  name: string
  type: string
  options?: string[]
  // What the number of days means. Without it, there are only dates.
  days: string
  canBeEmpty?: boolean
}

const SELECT = "h-8 w-full min-w-0 rounded-lg border bg-background px-2 text-sm"

/** The filters without counts: type, place, stock, photo, attachments, dates, fields and those of modules. */
export default function MoreFilters({ params, inventory, inventories, types, statuses, onChange }: Props) {
  const { t } = useTranslation()
  const { filters, error } = useSearchFilters(inventory)
  // Filters that were added but have no value yet, so they aren't in the address.
  const [added, setAdded] = useState<string[]>([])

  if (error) return <p role="alert" className="text-sm text-destructive">{error}</p>
  if (!filters) return <p className="text-sm text-muted-foreground">{t("search.loading")}</p>
  const { areas, fields, modules } = filters

  const set = (name: string, values: string | string[]) => onChange((next) => {
    next.delete(name)
    for (const value of [values].flat()) if (value) next.append(name, value)
  })
  const choice = (name: string, label: string, options: [string, string][]) => (
    <Labeled key={name} label={label}>
      {(id) => (
        <select id={id} className={SELECT} value={params.get(name) ?? ""} onChange={(event) => set(name, event.target.value)}>
          <option value="">{t("filteredList.all")}</option>
          {options.map(([value, text]) => <option key={value} value={value}>{text}</option>)}
        </select>
      )}
    </Labeled>
  )
  const several = (name: string, label: string, choices: SearchChoice[], textOf: (key: string) => string) => {
    const chosen = params.getAll(name)
    return (
      <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label={label}>
        {choices.map(({ key, count }) => (
          <Button
            key={key} type="button" size="sm" variant={chosen.includes(key) ? "default" : "outline"} aria-pressed={chosen.includes(key)}
            onClick={() => set(name, chosen.includes(key) ? chosen.filter((other) => other !== key) : [...chosen, key])}
          >
            {textOf(key)} ({count})
          </Button>
        ))}
      </div>
    )
  }
  const yesOrNo: [string, string][] = [["true", t("search.more.with")], ["false", t("search.more.without")]]

  const chosen = moreFilters(params)
  // Two fields can have the same key in different categories. The address only has the key.
  const byKey = [...new Map(fields.map((field) => [field.key, field])).values()]
  const ranges: RangeFilter[] = [
    { param: "quantity", name: t("search.more.quantity"), type: "number", days: "" },
    { param: "created", name: t("search.more.created"), type: "date", days: t("search.more.lastDays") },
    { param: "updated", name: t("search.more.updated"), type: "date", days: t("search.more.lastDays") },
    ...byKey.map((field) => ({
      param: `field.${field.key}`, type: field.field_type, options: field.options, days: t("search.more.days"), canBeEmpty: true,
      name: [getFieldLabel(field), field.categories.map(getCategoryLabel).join(", ")].filter(Boolean).join(" · "),
    })),
  ]
  const shown = ranges.filter(({ param }) => added.includes(param) || chosen.has(param))
  const remove = (param: string) => {
    setAdded(added.filter((other) => other !== param))
    onChange((next) => { for (const operation of ["from", "to", "days", "is", "empty"]) next.delete(`${param}.${operation}`) })
  }

  return (
    <div className="grid gap-4 rounded-xl border p-4 text-sm">
      {types.length > 0 && several("kind", t("search.more.type"), types, (key) => t(`search.types.${key}`, { defaultValue: key }))}
      {/* As long as everything is active, there is nothing to choose. */}
      {statuses.some(({ key }) => key !== "active") && several("status", t("entryStatus.status"), statuses, (key) => t(`entryStatus.names.${key}`, { defaultValue: key }))}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {choice("within", t("search.more.area"), getAreaOptions(areas).map(({ area, label }) => [
          area.uuid,
          inventory === "all" ? `${label} (${inventories.find(({ uuid }) => uuid === area.inventory)?.name ?? ""})` : label,
        ]))}
        {choice("place", t("search.more.place"), (["no_box", "direct", "none"] as const).map((value) => [value, t(`search.more.places.${value}`)]))}
        {choice("stock", t("search.more.stock"), (["low", "zero", "tracked", "untracked", "unnumbered"] as const).map((value) => [value, t(`search.more.stocks.${value}`)]))}
        {choice("image", t("search.more.photo"), yesOrNo)}
        {choice("attachment", t("search.more.attachment"), yesOrNo)}
        {modules.filter(({ choices }) => choices.length > 0).map(({ name, choices }) => choice(
          `module.${name}`, t(`search.moduleFilters.${name}.label`, { defaultValue: name }),
          choices.map((option) => [option.value, t(`search.moduleFilters.${name}.${option.value}`, { defaultValue: option.name })]),
        ))}
      </div>
      {shown.map((range) => (
        <fieldset key={range.param} className="flex min-w-0 flex-wrap items-end gap-3 border-t pt-4">
          <legend className="sr-only">{range.name}</legend>
          <span className="w-full font-medium" aria-hidden>{range.name}</span>
          <RangeInputs range={range} params={params} onSet={set} />
          <Button type="button" size="icon-sm" variant="ghost" aria-label={t("filteredList.remove", { name: range.name })} onClick={() => remove(range.param)}><XIcon /></Button>
        </fieldset>
      ))}
      <div className="flex flex-wrap items-center gap-3 border-t pt-4">
        {shown.length < ranges.length && (
          <select
            className={`${SELECT} sm:w-auto sm:max-w-sm`} value="" aria-label={t("search.more.addField")}
            onChange={(event) => setAdded([...added, event.target.value])}
          >
            <option value="">{t("search.more.addField")}</option>
            {ranges.filter((range) => !shown.includes(range)).map(({ param, name }) => <option key={param} value={param}>{name}</option>)}
          </select>
        )}
        {chosen.size > 0 && (
          <Button type="button" size="sm" variant="ghost" onClick={() => { setAdded([]); onChange(removeMoreFilters) }}><XIcon />{t("filteredList.reset")}</Button>
        )}
      </div>
    </div>
  )
}

function Labeled({ label, children }: { label: string; children: (id: string) => ReactNode }) {
  const id = useId()
  return <div className="grid min-w-0 content-start gap-1.5"><label htmlFor={id} className="font-medium">{label}</label>{children(id)}</div>
}

function RangeInputs({ range, params, onSet }: { range: RangeFilter; params: URLSearchParams; onSet: (name: string, values: string | string[]) => void }) {
  const { t } = useTranslation()
  const name = (operation: string) => `${range.param}.${operation}`
  // Searching with every key would search for the year 2 on the way to 2026.
  const input = (operation: string, type: "date" | "number", label: string, props: { min?: number; max?: number; step?: string } = {}) => {
    const value = params.get(name(operation)) ?? ""
    const commit = (element: HTMLInputElement) => { if (element.validity.valid && element.value !== value) onSet(name(operation), element.value) }
    return (
      <Labeled label={label}>
        {(id) => (
          <Input
            key={value} id={id} type={type} defaultValue={value} className="w-40" {...props}
            onBlur={(event) => commit(event.target)}
            onKeyDown={(event) => { if (event.key === "Enter") commit(event.currentTarget) }}
          />
        )}
      </Labeled>
    )
  }
  const toggle = (operation: "is" | "empty", value: string, text: string) => {
    const chosen = params.getAll(name(operation))
    const pressed = chosen.includes(value)
    return (
      <Button
        key={`${operation} ${value}`} type="button" size="sm" variant={pressed ? "default" : "outline"} aria-pressed={pressed}
        onClick={() => onSet(name(operation), pressed ? chosen.filter((other) => other !== value) : [...chosen, value])}
      >
        {text}
      </Button>
    )
  }
  // Only whole numbers of items can be in stock.
  const step = range.param === "quantity" ? "1" : "any"
  return (
    <>
      {range.type === "date" && <>{input("from", "date", t("search.more.from"))}{input("to", "date", t("search.more.to"))}{input("days", "number", range.days, { min: 0, max: 36500 })}</>}
      {range.type === "number" && <>{input("from", "number", t("search.more.from"), { step })}{input("to", "number", t("search.more.to"), { step })}</>}
      <div className="flex flex-wrap gap-1.5">
        {range.type === "boolean" && <>{toggle("is", "true", t("search.more.yes"))}{toggle("is", "false", t("search.more.no"))}</>}
        {range.type === "select" && range.options?.map((option) => toggle("is", option, option))}
        {range.canBeEmpty && toggle("empty", "true", t("search.more.empty"))}
      </div>
    </>
  )
}
