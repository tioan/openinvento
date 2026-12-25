import type { ReactNode } from "react"

type Props = { label: string; value: string; onChange: (value: string) => void; disabled?: boolean; children: ReactNode }

export function SelectField({ label, value, onChange, disabled, children }: Props) {
  return (
    <label className="grid gap-1.5 text-sm font-medium">
      {label}
      <select value={value} onChange={(event) => onChange(event.target.value)} disabled={disabled} className="h-9 w-full rounded-lg border bg-background px-2 font-normal">
        {children}
      </select>
    </label>
  )
}
