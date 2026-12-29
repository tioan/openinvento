import { useId } from "react"
import { useTranslation } from "react-i18next"

import { Input } from "@/components/ui/input"
import type { SheetProblem } from "@/utils/sheet-options"

/** A number with its unit and what is wrong with it. The text stays as typed, so that a field can be empty for a while. */
export default function NumberField({ label, value, onChange, unit, hint, problem, whole = false }: {
  label: string
  value: string
  onChange: (value: string) => void
  unit?: string
  hint?: string
  problem?: SheetProblem | null
  whole?: boolean
}) {
  const { t, i18n } = useTranslation()
  const id = useId()
  const number = (value: number | undefined) => value?.toLocaleString(i18n.language)
  return (
    <div className="grid min-w-0 content-start gap-1.5">
      <label htmlFor={id} className="text-sm font-medium">{label}{unit && ` (${unit})`}</label>
      <Input
        id={id}
        type="number"
        step={whole ? 1 : "any"}
        // The numeric keyboard of an iPhone has no minus, so only whole numbers ask for it.
        inputMode={whole ? "numeric" : undefined}
        className="h-9"
        value={value}
        aria-invalid={Boolean(problem)}
        aria-describedby={problem || hint ? `${id}-text` : undefined}
        onChange={(event) => onChange(event.target.value)}
      />
      {(problem || hint) && (
        <p id={`${id}-text`} className={problem ? "text-xs text-destructive" : "text-xs text-muted-foreground"}>
          {problem ? t(`labelBatches.sheet.errors.${problem.code}`, { min: number(problem.min), max: number(problem.max) }) : hint}
        </p>
      )}
    </div>
  )
}
