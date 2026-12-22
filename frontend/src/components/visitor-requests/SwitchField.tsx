import { useId, type ReactNode } from "react"

import { Switch } from "@/components/ui/switch"

type SwitchFieldProps = { checked: boolean; disabled?: boolean; onChange: (checked: boolean) => void; label: string; children?: ReactNode }

/** A switch with its label, and a hint as children. */
export default function SwitchField({ checked, disabled, onChange, label, children }: SwitchFieldProps) {
  const id = useId()
  return (
    <div className="flex items-start justify-between gap-4">
      <label htmlFor={id}>
        <span className="block font-medium">{label}</span>
        {children && <span className="block text-muted-foreground">{children}</span>}
      </label>
      <Switch id={id} checked={checked} disabled={disabled} onCheckedChange={onChange} />
    </div>
  )
}
