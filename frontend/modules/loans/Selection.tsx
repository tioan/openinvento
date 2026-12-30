import type { ReactNode } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"

type SelectBoxProps = {
  // What is selected, for screen readers.
  name: string
  checked: boolean
  disabled: boolean
  onChange: (checked: boolean) => void
}

/** Chooses one row of a list for the actions of the SelectionBar. */
export function SelectBox({ name, checked, disabled, onChange }: SelectBoxProps) {
  const { t } = useTranslation()
  return (
    <label className="-m-3 flex size-11 shrink-0 cursor-pointer items-center justify-center">
      <input type="checkbox" className="size-5" aria-label={t("loans.selection.select", { name })} checked={checked} disabled={disabled} onChange={(event) => onChange(event.target.checked)} />
    </label>
  )
}

type SelectionBarProps = {
  count: number
  disabled: boolean
  onClear: () => void
  // The actions for the selected rows.
  children: ReactNode
}

/** Belongs below a list. It stays in view while the list is scrolled, and is only there while something is selected. */
export function SelectionBar({ count, disabled, onClear, children }: SelectionBarProps) {
  const { t } = useTranslation()
  if (count === 0) return null
  return (
    <div data-bottom-bar className="sticky bottom-4 z-10 flex flex-wrap items-center gap-2 rounded-xl border bg-popover p-3 text-popover-foreground shadow-lg">
      <p className="mr-auto text-sm font-medium" role="status">{t("loans.selection.count", { count })}</p>
      {children}
      <Button type="button" variant="ghost" size="sm" disabled={disabled} onClick={onClear}>{t("loans.selection.clear")}</Button>
    </div>
  )
}
