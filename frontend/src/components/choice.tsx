import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"

type Option = string | number

type GroupProps<T> = {
  label: string
  options: readonly T[]
  textOf: (option: T) => string
  countOf?: (option: T) => number
  /** Those that can't be chosen now. */
  disabledOf?: (option: T) => boolean
  /** Small where it filters a list, or follows another choice. */
  size?: "default" | "sm"
  className?: string
}

type PressProps<T> = { isPressed: (option: T) => boolean; onPress: (option: T) => void }

function Group<T extends Option>({ label, options, textOf, countOf, disabledOf, size = "default", className, isPressed, onPress }: GroupProps<T> & PressProps<T>) {
  const { i18n } = useTranslation()
  return (
    <div className={cn("flex flex-wrap", size === "sm" ? "gap-1.5" : "gap-2", className)} role="group" aria-label={label}>
      {options.map((option) => (
        <Button
          key={option} type="button" size={size} variant={isPressed(option) ? "default" : "outline"} className="max-w-full"
          aria-pressed={isPressed(option)} data-value={option} disabled={disabledOf?.(option)} onClick={() => onPress(option)}
        >
          {/* A long name is cut off, the number behind it stays. */}
          <span className="truncate">{textOf(option)}</span>
          {countOf && <span className="tabular-nums opacity-70">{countOf(option).toLocaleString(i18n.language)}</span>}
        </Button>
      ))}
    </div>
  )
}

type ChoiceProps<T> = GroupProps<T> & { value: T; onChange: (option: T) => void }

/** One of a few, as buttons next to each other: what a page shows, or how it filters. */
export default function Choice<T extends Option>({ value, onChange, ...group }: ChoiceProps<T>) {
  return <Group {...group} isPressed={(option) => option === value} onPress={onChange} />
}

type ChoicesProps<T> = GroupProps<T> & {
  values: readonly T[]
  /** Gets what is chosen now, and the one that was pressed. */
  onChange: (values: T[], pressed: T) => void
}

/** Any of a few, as the same buttons: each one is switched on and off by itself. */
export function Choices<T extends Option>({ values, onChange, ...group }: ChoicesProps<T>) {
  const toggled = (option: T) => values.includes(option) ? values.filter((other) => other !== option) : [...values, option]
  return <Group {...group} isPressed={(option) => values.includes(option)} onPress={(option) => onChange(toggled(option), option)} />
}
