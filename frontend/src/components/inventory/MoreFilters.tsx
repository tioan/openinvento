import { useEffect, useId, useState, type ReactNode } from "react"
import { useTranslation } from "react-i18next"
import { XIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { inventoryApi, type Inventory, type SearchChoice, type SearchField, type SearchFilters } from "@/utils/api/inventory"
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

const SELECT = "h-8 w-full min-w-0 rounded-lg border bg-background px-2 text-sm"

/** The filters without counts: type, place, stock, photo, attachments, fields and those of modules. */
export default function MoreFilters({ params, inventory, inventories, types, onChange }: Props) {
  const { t } = useTranslation()
  const [loaded, setLoaded] = useState<{ inventory: string; filters: SearchFilters } | null>(null)
  const [error, setError] = useState("")
  // Fields that were added but have no value yet, so they aren't in the address.
  const [added, setAdded] = useState<string[]>([])
  useEffect(() => {
    let active = true
    inventoryApi.searchFilters(inventory).then(
      (filters) => { if (active) { setLoaded({ inventory, filters }); setError("") } },
      (reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : t("search.errors.search")) },
    )
    return () => { active = false }
  }, [inventory, t])

  if (error) return <p role="alert" className="text-sm text-destructive">{error}</p>
  if (loaded?.inventory !== inventory) return <p className="text-sm text-muted-foreground">{t("search.loading")}</p>
  const { areas, fields, modules } = loaded.filters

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
  const shownFields = byKey.filter(({ key }) => added.includes(key) || chosen.has(`field.${key}`))
  const nameOf = (field: SearchField) => [getFieldLabel(field), field.categories.map(getCategoryLabel).join(", ")].filter(Boolean).join(" · ")
  const removeField = (key: string) => {
    setAdded(added.filter((other) => other !== key))
    onChange((next) => { for (const operation of ["from", "to", "days", "is"]) next.delete(`field.${key}.${operation}`) })
  }

  return (
    <div className="grid gap-4 rounded-xl border p-4 text-sm">
      {types.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label={t("search.more.type")}>
          {types.map(({ key, count }) => (
            <Button
              key={key} type="button" size="sm" variant={kinds.includes(key) ? "default" : "outline"} aria-pressed={kinds.includes(key)}
              onClick={() => set("kind", kinds.includes(key) ? kinds.filter((other) => other !== key) : [...kinds, key])}
            >
              {t(`search.types.${key}`, { defaultValue: key })} ({count})
            </Button>
          ))}
        </div>
      )}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {choice("within", t("search.more.area"), areas.map((area) => [
          area.uuid,
          inventory === "all" ? `${area.name} (${inventories.find(({ uuid }) => uuid === area.inventory)?.name ?? ""})` : area.name,
        ]))}
        {choice("stock", t("search.more.stock"), (["low", "zero", "tracked", "untracked"] as const).map((value) => [value, t(`search.more.stocks.${value}`)]))}
        {choice("image", t("search.more.photo"), yesOrNo)}
        {choice("attachment", t("search.more.attachment"), yesOrNo)}
        {modules.map(({ name, choices }) => choice(
          `module.${name}`, t(`search.moduleFilters.${name}.label`, { defaultValue: name }),
          choices.map((option) => [option.value, t(`search.moduleFilters.${name}.${option.value}`, { defaultValue: option.name })]),
        ))}
      </div>
      {shownFields.map((field) => (
        <fieldset key={field.key} className="flex min-w-0 flex-wrap items-end gap-3 border-t pt-4">
          <legend className="sr-only">{nameOf(field)}</legend>
          <span className="w-full font-medium" aria-hidden>{nameOf(field)}</span>
          <FieldFilter field={field} params={params} onSet={set} />
          <Button type="button" size="icon-sm" variant="ghost" aria-label={t("filteredList.remove", { name: nameOf(field) })} onClick={() => removeField(field.key)}><XIcon /></Button>
        </fieldset>
      ))}
      <div className="flex flex-wrap items-center gap-3 border-t pt-4">
        {shownFields.length < byKey.length && (
          <select
            className={`${SELECT} sm:w-auto sm:max-w-sm`} value="" aria-label={t("search.more.addField")}
            onChange={(event) => setAdded([...added, event.target.value])}
          >
            <option value="">{t("search.more.addField")}</option>
            {byKey.filter((field) => !shownFields.includes(field)).map((field) => <option key={field.key} value={field.key}>{nameOf(field)}</option>)}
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

function FieldFilter({ field, params, onSet }: { field: SearchField; params: URLSearchParams; onSet: (name: string, values: string | string[]) => void }) {
  const { t } = useTranslation()
  const name = (operation: string) => `field.${field.key}.${operation}`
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
  const chosen = params.getAll(name("is"))
  switch (field.field_type) {
    case "date":
      return <>{input("from", "date", t("search.more.from"))}{input("to", "date", t("search.more.to"))}{input("days", "number", t("search.more.days"), { min: 0, max: 36500 })}</>
    case "number":
      return <>{input("from", "number", t("search.more.from"), { step: "any" })}{input("to", "number", t("search.more.to"), { step: "any" })}</>
    default: {
      const options: [string, string][] = field.field_type === "boolean"
        ? [["true", t("search.more.yes")], ["false", t("search.more.no")]]
        : field.options.map((option) => [option, option])
      return (
        <div className="flex flex-wrap gap-1.5">
          {options.map(([value, text]) => (
            <Button
              key={value} type="button" size="sm" variant={chosen.includes(value) ? "default" : "outline"} aria-pressed={chosen.includes(value)}
              onClick={() => onSet(name("is"), chosen.includes(value) ? chosen.filter((other) => other !== value) : [...chosen, value])}
            >
              {text}
            </Button>
          ))}
        </div>
      )
    }
  }
}
