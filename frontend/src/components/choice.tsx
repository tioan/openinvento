import { Button } from "@/components/ui/button"

type ChoiceProps<T> = { label: string; options: readonly T[]; value: T; textOf: (option: T) => string; countOf?: (option: T) => number; onChange: (option: T) => void }

/** One of a few, as buttons next to each other: what a page shows, or how it filters. */
export default function Choice<T extends string | number>({ label, options, value, textOf, countOf, onChange }: ChoiceProps<T>) {
  return (
    <div className="flex flex-wrap gap-2" role="group" aria-label={label}>
      {options.map((option) => (
        <Button key={option} type="button" variant={option === value ? "default" : "outline"} aria-pressed={option === value} onClick={() => onChange(option)}>
          {textOf(option)}
          {countOf && <span className="tabular-nums opacity-70">{countOf(option)}</span>}
        </Button>
      ))}
    </div>
  )
}
