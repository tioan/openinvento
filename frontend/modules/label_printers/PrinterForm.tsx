import { useState } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

import { requestErrorText, type Administration, type PrinterChanges, type PrinterSetup } from "./api"
import { selectClass } from "./fields"

export default function PrinterForm({ printer, administration, selectedInventory, onSave, onClose }: {
  /** Without it, the form is for a new one. */
  printer?: PrinterSetup
  administration: Administration
  selectedInventory?: string | null
  onSave: (values: PrinterChanges) => Promise<void>
  onClose: () => void
}) {
  const { t } = useTranslation()
  const [name, setName] = useState(printer?.name ?? "")
  const [host, setHost] = useState(printer?.host ?? "")
  const [media, setMedia] = useState(printer?.media ?? administration.media[0].id)
  const [halfCut, setHalfCut] = useState(printer?.half_cut ?? true)
  const [inventories, setInventories] = useState(() => new Set(printer?.inventories ?? (selectedInventory ? [selectedInventory] : [])))
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")

  function toggle(uuid: string) {
    setInventories((current) => {
      const next = new Set(current)
      if (!next.delete(uuid)) next.add(uuid)
      return next
    })
  }

  async function save(event: React.FormEvent) {
    event.preventDefault()
    setSaving(true)
    setError("")
    try {
      await onSave({ name: name.trim(), host: host.trim(), media, half_cut: halfCut, inventories: [...inventories] })
    } catch (reason) {
      setError(requestErrorText(t, reason))
      setSaving(false)
    }
  }

  return (
    <form className="grid gap-4" onSubmit={(event) => void save(event)}>
      <label className="grid gap-1.5 text-sm font-medium">
        {t("labelPrinters.setup.name")}
        <Input value={name} onChange={(event) => setName(event.target.value)} maxLength={100} required autoComplete="off" />
      </label>
      <p className="text-sm text-muted-foreground">{t("labelPrinters.setup.models")}</p>
      <label className="grid gap-1.5 text-sm font-medium">
        {t("labelPrinters.setup.host")}
        <Input value={host} onChange={(event) => setHost(event.target.value)} maxLength={253} required autoComplete="off" autoCapitalize="none" spellCheck={false} />
        <span className="font-normal text-muted-foreground">{t("labelPrinters.setup.hostHint")}</span>
      </label>
      <label className="grid gap-1.5 text-sm font-medium">
        {t("labelPrinters.setup.tape")}
        <select className={selectClass} value={media} onChange={(event) => setMedia(event.target.value)}>
          {administration.media.map(({ id, width_mm }) => <option key={id} value={id}>{t("labelPrinters.setup.tapeWidth", { width: width_mm })}</option>)}
        </select>
      </label>
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1" checked={halfCut} onChange={(event) => setHalfCut(event.target.checked)} />
        <span>
          <span className="block font-medium">{t("labelPrinters.setup.halfCut")}</span>
          <span className="block text-muted-foreground">{t("labelPrinters.setup.halfCutHint")}</span>
        </span>
      </label>
      <fieldset className="grid gap-2">
        <legend className="mb-1.5 text-sm font-medium">{t("labelPrinters.setup.inventories")}</legend>
        {administration.inventories.map((inventory) => (
          <label key={inventory.uuid} className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={inventories.has(inventory.uuid)} onChange={() => toggle(inventory.uuid)} />
            <span className="min-w-0 wrap-anywhere">{inventory.name}</span>
          </label>
        ))}
      </fieldset>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" disabled={saving}>{t("labelPrinters.setup.save")}</Button>
        <Button type="button" variant="outline" onClick={onClose}>{t("labelPrinters.close")}</Button>
      </div>
    </form>
  )
}
