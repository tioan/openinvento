import { useId, useRef } from "react"
import { useTranslation } from "react-i18next"
import { XIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Select, SelectContent, SelectItem, SelectTrigger } from "@/components/ui/select"
import { getCategoryLabel } from "@/utils/i18n-labels"

import { FILTER_PARAMS, type FilterOption, type FilterParam, type Filters } from "./filters"

type ListProps = {
  label: string
  options: FilterOption[]
  chosen: string[]
  nameOf: (option: FilterOption) => string
  onChange: (keys: string[]) => void
}

/** A list to choose one or more from. Each choice is a button below it that takes it back. */
function FilterList({ label, options, chosen, nameOf, onChange }: ListProps) {
  const { t } = useTranslation()
  const id = useId()
  const trigger = useRef<HTMLButtonElement>(null)
  return (
    <div className="grid min-w-0 content-start gap-1.5">
      <span id={id} className="font-medium">{label}</span>
      <Select multiple value={chosen} onValueChange={onChange}>
        <SelectTrigger ref={trigger} className="w-full" aria-labelledby={`${id} ${id}-choice`}>
          <span id={`${id}-choice`} className="truncate">{t(chosen.length > 0 ? "filteredList.addMore" : "filteredList.all")}</span>
        </SelectTrigger>
        <SelectContent alignItemWithTrigger={false} align="start" className="max-h-[min(var(--available-height),24rem)]">
          {options.map((option) => (
            <SelectItem key={option.key} value={option.key} label={nameOf(option)}>
              <span className="truncate">{nameOf(option)}</span><span className="text-muted-foreground">({option.count})</span>
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {chosen.length > 0 && (
        <ul className="flex flex-wrap gap-1.5">
          {options.filter(({ key }) => chosen.includes(key)).map((option) => (
            <li key={option.key} className="max-w-full">
              <Button
                type="button" size="sm" className="max-w-full" aria-label={t("filteredList.remove", { name: nameOf(option) })}
                onClick={() => { onChange(chosen.filter((key) => key !== option.key)); trigger.current?.focus() }}
              >
                <span className="truncate">{nameOf(option)} ({option.count})</span><XIcon />
              </Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

type FilterFieldsProps = {
  options: Record<FilterParam, FilterOption[]>
  filters: Filters
  // How many items were found, or null while the search says it.
  count: number | null
  // Visitors read "product type". Members know it as the category.
  typeLabel?: string
  onChange: (filters: Filters) => void
}

/** Filters a list by manufacturer, product type and tags. Those without any value aren't shown. */
export default function FilterFields({ options, filters, count, typeLabel, onChange }: FilterFieldsProps) {
  const { t } = useTranslation()
  const active = FILTER_PARAMS.some((param) => filters[param].length > 0)
  if (FILTER_PARAMS.every((param) => options[param].length === 0)) return null
  const nameOf = (param: FilterParam) => ({ name }: FilterOption) => !name ? t("filteredList.none") : param === "type" ? getCategoryLabel(name) : name
  return (
    <div className="grid gap-4 text-sm" role="group" aria-label={t("filteredList.label")}>
      <div className="grid gap-4 sm:grid-cols-2">
        {(["manufacturer", "type"] as const).map((param) => options[param].length > 0 && (
          <FilterList
            key={param} label={(param === "type" && typeLabel) || t(`filteredList.${param}`)} options={options[param]} chosen={filters[param]} nameOf={nameOf(param)}
            onChange={(keys) => onChange({ ...filters, [param]: keys })}
          />
        ))}
      </div>
      {options.tag.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label={t("filteredList.tag")}>
          {options.tag.map(({ key, name, count: tagged }) => {
            const chosen = filters.tag.includes(key)
            return (
              <Button
                key={key} type="button" size="sm" variant={chosen ? "default" : "outline"} className="max-w-full" aria-pressed={chosen}
                onClick={() => onChange({ ...filters, tag: chosen ? filters.tag.filter((other) => other !== key) : [...filters.tag, key] })}
              >
                <span className="truncate">{name || t("filteredList.noTags")} ({tagged})</span>
              </Button>
            )
          })}
        </div>
      )}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 empty:hidden">
        {active && <Button type="button" size="sm" variant="ghost" onClick={() => onChange({ manufacturer: [], type: [], tag: [] })}><XIcon />{t("filteredList.reset")}</Button>}
        <p className="text-muted-foreground empty:hidden" role="status">{active && count !== null && t("filteredList.found", { count })}</p>
      </div>
    </div>
  )
}
