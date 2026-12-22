import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"

import { Switch } from "@/components/ui/switch"

import { loansApi, type LoanSettings } from "./api"

type LoanSettingsSectionProps = {
  inventory: string
  onError: (message: string | null) => void
}

/** Settings of the loans module for one inventory. */
export default function LoanSettingsSection({ inventory, onError }: LoanSettingsSectionProps) {
  const { t } = useTranslation()
  const [settings, setSettings] = useState<LoanSettings | null>(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    let active = true
    // Without the settings the switch stays hidden; the rest of the page works without them.
    loansApi.getSettings(inventory).then((loaded) => { if (active) setSettings(loaded) }).catch(() => undefined)
    return () => { active = false }
  }, [inventory])

  async function save(show_names: boolean) {
    setSaving(true)
    onError(null)
    try {
      setSettings(await loansApi.updateSettings(inventory, { show_names }))
    } catch {
      onError(t("loans.errors.settings"))
    } finally {
      setSaving(false)
    }
  }

  if (!settings) return null

  return (
    <div className="flex items-start justify-between gap-4 rounded-xl border p-4 text-sm">
      <label htmlFor="loans-show-names">
        <span className="block font-medium">{t("loans.settings.showNames")}</span>
        <span className="block text-muted-foreground">{t("loans.settings.showNamesHint")}</span>
      </label>
      <Switch id="loans-show-names" checked={settings.show_names} disabled={saving} onCheckedChange={(checked: boolean) => void save(checked)} />
    </div>
  )
}
