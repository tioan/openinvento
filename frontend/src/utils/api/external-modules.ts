import { deleteData, fetchData, postData } from "./base"
import type { ModuleUse } from "./modules"
import type { ModuleProblem } from "./settings"

/** A module from outside of the image. After an installation or a removal, both versions differ until the next start. */
export type InstalledModule = { name: string; version: string | null; running_version: string | null; withdrawn: string | null }

export type InstallationJob = {
  name: string
  version: string
  state: "running" | "done" | "failed"
  step: "download" | "trial"
  error?: { code: string; detail: string }
}

/** start changes with every start of the server. It is null if the server can't restart itself. */
export type ExternalModulesStatus = {
  catalog: boolean
  installed: InstalledModule[]
  restart_needed: boolean
  job: InstallationJob | null
  start: string | null
}

/** The newest version of a module in the catalog. label and description are in English. */
export type CatalogModule = {
  name: string
  label: string
  description: string
  version: string
  license: string
  source: string
  uses: ModuleUse[]
  new_uses: ModuleUse[]
  problem: ModuleProblem | null
  installed_version: string | null
  is_update: boolean
  /** The same version as the installed one, which isn't loaded because of its files or its signature. */
  is_repair: boolean
}

/** created is the day on which the catalog was signed, like 2026-12-24, if it says so. */
export type ModuleCatalog = { modules: CatalogModule[]; created: string | null }

export const getExternalModules = () => fetchData<ExternalModulesStatus>("/api/external-modules/")

/** Makes the server ask the catalog. */
export const getModuleCatalog = () => fetchData<ModuleCatalog>("/api/external-modules/catalog/")

/** Starts an installation or an update. Its progress is in getExternalModules(). */
export const installModule = (name: string, version: string) => postData<InstallationJob>("/api/external-modules/catalog/", { name, version })

/** Answers before the server stops. */
export const restartServer = () => postData<void>("/api/external-modules/restart/")

export const removeModule = (name: string, deleteTables: boolean) =>
  deleteData<void>(`/api/external-modules/installed/${name}/`, deleteTables ? { delete_data: true } : undefined)
