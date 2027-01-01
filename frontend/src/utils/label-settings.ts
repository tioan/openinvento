import type { LabelSettings } from "@/components/inventory/codes/LabelPrinterPanel"

const KEY = "openinvento:label-settings"
const DEFAULTS: LabelSettings = { mediaId: "", layout: "large", printName: false }

/** What was chosen for the last label of an entry on this device. The panel replaces a size or layout that is gone. */
export function lastLabelSettings(): LabelSettings {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(KEY) ?? "{}")
    return stored && typeof stored === "object" ? { ...DEFAULTS, ...stored } : DEFAULTS
  } catch {
    return DEFAULTS
  }
}

export function rememberLabelSettings(settings: LabelSettings) {
  try {
    localStorage.setItem(KEY, JSON.stringify(settings))
  } catch {
    // Private windows may refuse it. Then the next label starts with the defaults.
  }
}
