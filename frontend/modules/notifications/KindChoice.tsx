import { useTranslation } from "react-i18next"

import { kindLabel, type NotificationKind } from "./api"

/** Checkboxes for the kinds of notifications. Kinds of disabled modules aren't shown, but stay chosen. */
export default function KindChoice({ kinds, chosen, disabled, onChange }: {
  kinds: NotificationKind[]
  chosen: string[]
  disabled: boolean
  onChange: (chosen: string[]) => void
}) {
  const { t } = useTranslation()
  return (
    <fieldset className="grid gap-2">
      <legend className="mb-2 text-sm font-medium">{t("modules.notifications.kindsTitle")}</legend>
      {kinds.map((kind) => (
        <label key={kind.kind} className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            className="size-4 shrink-0 accent-primary"
            checked={chosen.includes(kind.kind)}
            disabled={disabled}
            onChange={(event) => onChange(event.target.checked
              ? [...chosen, kind.kind]
              : chosen.filter((name) => name !== kind.kind))}
          />
          {kindLabel(t, kind)}
        </label>
      ))}
    </fieldset>
  )
}
