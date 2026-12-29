import { useId, useState, type ReactNode } from "react"
import { useTranslation } from "react-i18next"
import { XIcon } from "lucide-react"

import { Choices } from "@/components/choice"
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

// How the buttons of a field tell its values from "empty": no value starts like the other.
const IS = "is:"
const EMPTY = "empty"

/** The filters without counts: type, place, stock, photo, attachments, dates, fields and those of modules. */
export default function MoreFilters({ params, inventory, inventories, types, onChange }: Props) {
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
  const yesOrNo: [string, string][] = [["true", t("search.more.with")], ["false", t("search.more.without")]]

  const kinds = params.getAll("kind")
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
      {types.length > 0 && (
        <Choices
          size="sm" label={t("search.more.type")} options={types.map(({ key }) => key)} values={kinds}
          textOf={(key) => `${t(`search.types.${key}`, { defaultValue: key })} (${types.find((type) => type.key === key)?.count ?? 0})`}
          onChange={(chosenKinds) => set("kind", chosenKinds)}
        />
      )}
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
  // The values it can be are in one row with "empty", which is a parameter of its own.
  const values = range.type === "boolean" ? ["true", "false"] : range.type === "select" ? range.options ?? [] : []
  const options = [...values.map((value) => IS + value), ...(range.canBeEmpty ? [EMPTY] : [])]
  const chosen = [...params.getAll(name("is")).map((value) => IS + value), ...(params.getAll(name("empty")).includes("true") ? [EMPTY] : [])]
  const textOf = (option: string) => {
    if (option === EMPTY) return t("search.more.empty")
    const value = option.slice(IS.length)
    return range.type === "boolean" ? t(value === "true" ? "search.more.yes" : "search.more.no") : value
  }
  // Only whole numbers of items can be in stock.
  const step = range.param === "quantity" ? "1" : "any"
  return (
    <>
      {range.type === "date" && <>{input("from", "date", t("search.more.from"))}{input("to", "date", t("search.more.to"))}{input("days", "number", range.days, { min: 0, max: 36500 })}</>}
      {range.type === "number" && <>{input("from", "number", t("search.more.from"), { step })}{input("to", "number", t("search.more.to"), { step })}</>}
      {options.length > 0 && (
        <Choices
          size="sm" label={range.name} options={options} values={chosen} textOf={textOf}
          onChange={(next, pressed) => pressed === EMPTY
            ? onSet(name("empty"), next.includes(EMPTY) ? "true" : [])
            : onSet(name("is"), next.filter((option) => option !== EMPTY).map((option) => option.slice(IS.length)))}
        />
      )}
    </>
  )
}
