import { fetchData, patchData } from "./base"

const MODULES_CHANGED_EVENT = "openinvento:modules-changed"

/** The extension points a module lists under "uses" in its module.json (backend/modules/manifest.py). */
export type ModuleUse = "entry-card" | "entry-actions" | "dashboard-card" | "page" | "setting-page" | "list-actions" | "scan-actions" | "print-actions" | "user-setting-page" | "public-page" | "notify" | "outbound"

type EnabledModules = {
  modules: string[]
  uses: Record<string, ModuleUse[]>
  /** Modules with settings for each inventory in their module.json, and their English names as a fallback. */
  inventory_settings: Record<string, string>
}

let cachedModules: EnabledModules | null = null
let pendingRequest: Promise<EnabledModules> | null = null

async function loadEnabledModules(forceRefresh = false): Promise<EnabledModules> {
  if (!forceRefresh && cachedModules) return cachedModules
  if (pendingRequest) return pendingRequest
  pendingRequest = fetchData<EnabledModules>("/api/modules/")
    .then((result) => { cachedModules = result; return result })
    .finally(() => { pendingRequest = null })
  return pendingRequest
}

export async function getEnabledModules(forceRefresh = false): Promise<string[]> {
  return (await loadEnabledModules(forceRefresh)).modules
}

/** The enabled modules that list the given extension point in their module.json. */
export async function getModulesUsing(use: ModuleUse, forceRefresh = false): Promise<string[]> {
  const { modules, uses } = await loadEnabledModules(forceRefresh)
  return modules.filter((name) => uses[name]?.includes(use))
}

/** The enabled modules with settings for each inventory in their module.json, by name, with their English names. */
export async function getModulesWithInventorySettings(): Promise<Record<string, string>> {
  return (await loadEnabledModules()).inventory_settings
}

/** A setting from a module's module.json, with its value. Label, description and options are English fallback texts. */
export type ModuleSettingField = {
  key: string
  label: string
  description: string
  options: { value: string; label: string }[]
  min: number | null
  max: number | null
} & (
  | { type: "secret"; has_value: boolean; needs_value: boolean }
  | { type: "bool"; value: boolean }
  | { type: "number"; value: number | null }
  | { type: "string" | "select"; value: string | null }
)

export type ModuleSettingValue = string | number | boolean | null

const settingsPath = (module: string, inventoryUuid?: string) =>
  `/api/modules/${module}/settings/${inventoryUuid ? `${inventoryUuid}/` : ""}`

/** The settings of a module for the instance (administrators) or for one inventory. */
export async function getModuleSettings(module: string, inventoryUuid?: string) {
  return (await fetchData<{ fields: ModuleSettingField[] }>(settingsPath(module, inventoryUuid))).fields
}

/** Changes the given settings. null goes back to the default and removes a secret. */
export async function updateModuleSettings(module: string, values: Record<string, ModuleSettingValue>, inventoryUuid?: string) {
  return (await patchData<{ fields: ModuleSettingField[] }>(settingsPath(module, inventoryUuid), values)).fields
}

export function refreshEnabledModules() {
  cachedModules = null
  if (typeof window !== "undefined") window.dispatchEvent(new Event(MODULES_CHANGED_EVENT))
}

export { MODULES_CHANGED_EVENT }
