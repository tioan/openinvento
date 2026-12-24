import { deleteData, downloadFile, fetchData, patchData, postData } from "./base"
import { refreshEnabledModules, type ModuleUse } from "./modules"


export const ENTRY_HISTORY_KEPT = ["forever", "5_years", "2_years", "1_year", "off"] as const
export type EntryHistoryKept = (typeof ENTRY_HISTORY_KEPT)[number]

export type InstanceSettings = {
  allow_email_login: boolean
  allow_signup: boolean
  /** Also true without the login by email, if the instance has a mail server for notifications. */
  users_have_email: boolean
  qr_codes_include_url: boolean
  entry_history: EntryHistoryKept
  history_keeps_names: boolean
  history_keeps_attachment_names: boolean
  enabled_modules: string[]
  available_modules: AvailableModule[]
}

/** A module as its module.json describes it; label and description are the English fallback texts. */
export type AvailableModule = { name: string; label: string; description: string; uses: ModuleUse[]; has_settings: boolean; problem: ModuleProblem | null; external: ExternalModuleDetails | null }

/** Only for modules from outside of the image. */
export type ExternalModuleDetails = { version: string; license: string; source: string }

/** Why a module can't run on this instance. The code is translated below settings.admin.modules.problems. */
export type ModuleProblem = {
  code: "needs_newer_core" | "needs_newer_module" | "switched_off" | "files_missing" | "files_changed" | "not_trusted" | "name_taken" | "import_failed" | "start_failed"
  missing: string[]
}


export async function getInstanceSettings() {
  return fetchData<InstanceSettings>('/api/instance-settings/')
}

export async function updateInstanceSettings(settings: Partial<InstanceSettings>) {
  const updated = await patchData<InstanceSettings>('/api/instance-settings/', settings)
  if (settings.enabled_modules !== undefined) refreshEnabledModules()
  return updated
}

export async function downloadInstanceBackup() {
  return downloadFile('/api/instance-settings/backup/', 'openinvento-instance-backup.zip')
}

export type ReleaseEntry = {
  tag_name: string | null
  name: string | null
  body?: string | null
  published_at?: string | null
  html_url?: string | null
}

export type VersionCheck = {
  current_version: string
  newer_version_available: boolean
  latest_release: ReleaseEntry | null
  changelog: ReleaseEntry[]
}

export async function fetchVersionCheck() {
  return fetchData<VersionCheck>('/api/instance-settings/version-check/')
}

export type AdminUser = {
  uuid: string
  username: string
  email?: string
  name: string
  is_superuser: boolean
  require_reset: boolean
  image: string | null
}

export type UserInput = {
  username: string
  email?: string
  name: string
  password?: string
  is_superuser?: boolean
}

export async function getUsers() {
  return fetchData<AdminUser[]>('/api/users/')
}

export async function addUser(user: UserInput) {
  return postData<AdminUser>('/api/users/', user)
}

export async function updateUser(uuid: string, user: Partial<UserInput>) {
  return patchData<AdminUser>(`/api/users/${uuid}/`, user)
}

export async function deleteUser(uuid: string) {
  return deleteData<void>(`/api/users/${uuid}/`)
}

export async function removeUserImage(uuid: string) {
  return deleteData<void>(`/api/users/${uuid}/image/`)
}

export type APIKeyScope = "read" | "write" | "admin"
export const API_KEY_SCOPES: readonly APIKeyScope[] = ["read", "write", "admin"]
export type APIKey = {
  id: string
  name: string
  prefix: string
  created: string
  expiry_date: string | null
  revoked: boolean
  scope: APIKeyScope
}

export async function getAPIKeys() {
  return fetchData<APIKey[]>('/api/api-keys/')
}

export async function createAPIKey(name: string, scope: APIKeyScope) {
  return postData<APIKey & { key: string }>('/api/api-keys/', { name, scope })
}

export async function renameAPIKey(id: string, name: string) {
  return patchData<APIKey>(`/api/api-keys/${id}/`, { name })
}

export async function revokeAPIKey(id: string) {
  return deleteData<void>(`/api/api-keys/${id}/`)
}
