import { useCallback, useEffect, useState } from "react"
import { useNavigate, useParams } from "react-router"
import { ArrowLeft, Blocks, Copy, Download, KeyRound, Plus, Settings2, Trash2, TriangleAlert, Users, Database, History, QrCode, Plug, Tags, LayoutTemplate } from "lucide-react"
import { useTranslation } from "react-i18next"
import BaseScreen from "@/layouts/BaseScreen"
import { Button } from "@/components/ui/button"
import {
  Combobox,
  ComboboxCollection,
  ComboboxContent,
  ComboboxEmpty,
  ComboboxGroup,
  ComboboxInput,
  ComboboxItem,
  ComboboxLabel,
  ComboboxList,
} from "@/components/ui/combobox"
import {
  clearSelectedInventory,
  getAvailableInventories,
  inventoryApi,
  setAvailableInventories,
  type Inventory,
  type InventoryAction,
  type InventoryMembership,
  type InventoryRole,
  type InventoryUser,
  type LabelCodeGrouping,
  type ThirdPartyProviderConfiguration,
  memberThingKeys,
} from "@/utils/api/inventory"
import { Input } from "@/components/ui/input"
import { MembersSection } from "@/components/inventory-settings/MembersSection"
import InventoryHistorySection from "@/components/inventory-settings/InventoryHistorySection"
import { TemplatesSection } from "@/components/inventory-settings/TemplatesSection"
import { InventoryImportSection } from "@/components/inventory/InventoryImportSection"
import { getCurrentSession } from "@/utils/api/auth"
import { getErrorCode } from "@/utils/api/base"
import { useAccess } from "@/hooks/use-can"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import { LABEL_CODE_GROUPINGS, formatLabelCode } from "@/utils/label-code"
import { SettingsMenu } from "@/components/settings/SettingsMenu"
import { ModuleSettingsForm } from "@/components/settings/ModuleSettingsForm"
import { getModulesUsing, getModulesWithInventorySettings, MODULES_CHANGED_EVENT } from "@/utils/api/modules"
import { getSettingPageRegistrations } from "@/slots/slot-manager"
import { deleteOrConfirm } from "@/utils/delete-in-use"

/** The time zones the browser knows, and the stored one if it isn't among them. */
function timeZoneChoices(stored: string) {
  return [...new Set(["UTC", ...Intl.supportedValuesOf("timeZone"), ...(stored ? [stored] : [])])].sort()
}

export default function InventorySettingsPage() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { section } = useParams<{ section?: string }>()
  const { selectedInventoryUuid } = useSelectedInventory()
  const [membership, setMembership] = useState<InventoryMembership | null>(null)
  const can = useAccess()
  const [isAdmin, setIsAdmin] = useState(false)
  const [ownUuid, setOwnUuid] = useState<string | null>(null)
  const [inventoryName, setInventoryName] = useState("")
  const [nameChanged, setNameChanged] = useState(false)
  // The page is loading until the settings of the selected inventory have been fetched once.
  const [loadedInventoryUuid, setLoadedInventoryUuid] = useState<string | null | undefined>(undefined)
  const loading = loadedInventoryUuid !== selectedInventoryUuid
  const [saving, setSaving] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [exportHistoryNames, setExportHistoryNames] = useState(true)
  const [error, setError] = useState("")
  const [providers, setProviders] = useState<Awaited<ReturnType<typeof inventoryApi.listThirdPartyProviders>>>([])
  const [configurations, setConfigurations] = useState<ThirdPartyProviderConfiguration[]>([])
  const [configurationIndex, setConfigurationIndex] = useState(0)
  const [providerName, setProviderName] = useState("")
  const [providerKey, setProviderKey] = useState("")
  const [providerModel, setProviderModel] = useState("")
  const [tags, setTags] = useState<Awaited<ReturnType<typeof inventoryApi.listTags>>>([])
  const [tagName, setTagName] = useState("")
  const [tagColor, setTagColor] = useState("#6b7280")
  const [editingTag, setEditingTag] = useState<string | null>(null)
  const [enabledSettingModules, setEnabledSettingModules] = useState<string[]>([])
  const [modulesWithSettings, setModulesWithSettings] = useState<Record<string, string>>({})
  useEffect(() => {
    const load = () => {
      void getModulesUsing("setting-page", true).then(setEnabledSettingModules).catch(() => setEnabledSettingModules([]))
      void getModulesWithInventorySettings().then(setModulesWithSettings).catch(() => setModulesWithSettings({}))
    }
    load()
    window.addEventListener(MODULES_CHANGED_EVENT, load)
    return () => window.removeEventListener(MODULES_CHANGED_EVENT, load)
  }, [])
  
  const providerConfigurationGroups = configurations.reduce<Array<{ label: string; items: ThirdPartyProviderConfiguration[] }>>((groups, configuration) => {
    const group = groups.find((item) => item.label === configuration.type_label)
    if (group) group.items.push(configuration)
    else groups.push({ label: configuration.type_label, items: [configuration] })
    return groups
  }, [])

  // State is set only when the requests settle, never synchronously in the effect.
  const load = useCallback(() => {
    const inventoryUuid = selectedInventoryUuid
    const fetchSettings = async () => {
      const availableConfigurations = await inventoryApi.listThirdPartyProviderConfigurations()
      if (!inventoryUuid) return { availableConfigurations, inventory: null }
      const loadedMembership = await inventoryApi.getMembership(inventoryUuid)
      const loadedProviders = await inventoryApi.listThirdPartyProviders(inventoryUuid)
      const loadedTags = await inventoryApi.listTags()
      return { availableConfigurations, inventory: { loadedMembership, loadedProviders, loadedTags } }
    }
    return fetchSettings().then(({ availableConfigurations, inventory }) => {
      setError("")
      setConfigurations(availableConfigurations)
      setProviderModel(availableConfigurations[0]?.default_model ?? "")
      if (!inventory) return
      setProviders(inventory.loadedProviders)
      setTags(inventory.loadedTags)
      setInventoryName(inventory.loadedMembership.inventory.name)
      setMembership(inventory.loadedMembership)
      // Only the admin-only controls need the session, so a slow or failed request does not block the page.
      void getCurrentSession()
        .catch(() => null)
        .then((session) => {
          setIsAdmin(Boolean(session?.user?.is_superuser))
          setOwnUuid(session?.user?.uuid ?? null)
        })
    }, (reason: unknown) => {
      setError(reason instanceof Error ? reason.message : t("settings.inventory.loadError"))
    }).finally(() => setLoadedInventoryUuid(inventoryUuid))
  }, [selectedInventoryUuid, t])

  async function saveTag() {
    if (!membership || !tagName.trim()) return
    setSaving(true)
    setError("")
    try {
      const payload = { name: tagName.trim(), color: tagColor }
      if (editingTag) {
        await inventoryApi.updateTag(editingTag, payload)
      } else {
        await inventoryApi.createTag({ inventory: membership.inventory.uuid, ...payload })
      }

      setTagName("")
      setTagColor("#6b7280")
      setEditingTag(null)
      setTags(await inventoryApi.listTags())
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("settings.inventory.saveError"))
    } finally {
      setSaving(false)
    }
  }

  async function deleteTag(uuid: string) {
    if (!window.confirm(t("settings.inventory.tags.deleteConfirm"))) return
    try {
      await inventoryApi.deleteTag(uuid)
      setTags(await inventoryApi.listTags())
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("settings.inventory.saveError"))
    }
  }

  async function saveTimeZone(timeZone: string) {
    if (!membership) return
    setSaving(true)
    setError("")
    try {
      const updatedInventory = await inventoryApi.updateInventory(membership.inventory.uuid, { time_zone: timeZone })
      // The user may have switched to another inventory while this was saving.
      setMembership((current) =>
        current?.inventory.uuid === updatedInventory.uuid
          ? { ...current, inventory: { ...current.inventory, time_zone: updatedInventory.time_zone } }
          : current
      )
      setAvailableInventories(getAvailableInventories().map((inventory: Inventory) => inventory.uuid === updatedInventory.uuid ? { ...inventory, time_zone: updatedInventory.time_zone } : inventory))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("settings.inventory.saveError"))
    } finally {
      setSaving(false)
    }
  }

  async function saveLabelCodeGrouping(grouping: LabelCodeGrouping) {
    if (!membership) return
    setSaving(true)
    setError("")
    try {
      const updatedInventory = await inventoryApi.updateInventory(membership.inventory.uuid, { label_code_grouping: grouping })
      // The user may have switched to another inventory while this was saving.
      setMembership((current) =>
        current?.inventory.uuid === updatedInventory.uuid
          ? { ...current, inventory: { ...current.inventory, label_code_grouping: updatedInventory.label_code_grouping } }
          : current
      )
      setAvailableInventories(getAvailableInventories().map((inventory: Inventory) => inventory.uuid === updatedInventory.uuid ? { ...inventory, label_code_grouping: updatedInventory.label_code_grouping } : inventory))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("settings.inventory.labelCodes.saveError"))
    } finally {
      setSaving(false)
    }
  }

  useEffect(() => {
    if (window.location.hash === "#third-party-providers") navigate("/app/inventory-settings/providers", { replace: true })
  }, [navigate])

  async function saveProvider() {
    const configuration = configurations[configurationIndex]
    if (!membership || !configuration || !providerName.trim() || (configuration.requires_api_key && !providerKey.trim()) || (configuration.requires_model && !providerModel.trim())) return
    setSaving(true)
    setError("")
    try {
      await inventoryApi.createThirdPartyProvider(
        { inventory: membership.inventory.uuid, provider: configuration.provider, type: configuration.type, name: providerName.trim(), ...(configuration.requires_api_key 
          ? { api_key: providerKey.trim() } 
          : {}), ...(configuration.requires_model ? { model_name: providerModel.trim() } : {}) 
        })
      setProviderKey("")
      setProviderModel(configuration.default_model ?? "")
      setProviderName("")
      setProviders(await inventoryApi.listThirdPartyProviders(membership.inventory.uuid))
    } catch (reason) { setError(reason instanceof Error ? reason.message : t("settings.inventory.saveError")) }
    finally { setSaving(false) }
  }

  async function removeProvider(uuid: string) {
    if (!membership) return
    setSaving(true)
    try {
      await inventoryApi.deleteThirdPartyProvider(uuid)
      setProviders(await inventoryApi.listThirdPartyProviders(membership.inventory.uuid))
    } catch (reason) { setError(reason instanceof Error ? reason.message : t("settings.inventory.saveError")) }
    finally { setSaving(false) }
  }

  useEffect(() => {
    void load()
  }, [load])

  useEffect(() => {
    if (!nameChanged || !membership) return

    const timeout = window.setTimeout(async () => {
      setSaving(true)
      setError("")
      try {
        const updatedInventory = await inventoryApi.updateInventory(membership.inventory.uuid, { name: inventoryName })
        // Only the name: a slower response must not undo a grouping saved in the meantime.
        setMembership((current) => current?.inventory.uuid === updatedInventory.uuid ? { ...current, inventory: { ...current.inventory, name: updatedInventory.name } } : current)
        setNameChanged(false)
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : t("settings.inventory.saveError"))
      } finally {
        setSaving(false)
      }
    }, 1000)

    return () => window.clearTimeout(timeout)
  }, [inventoryName, membership, nameChanged, t])

  async function addMember(user: string, role: InventoryRole) {
    if (!membership) return
    setSaving(true)
    try {
      await inventoryApi.addMember(membership.inventory.uuid, user, role)
      await load()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("settings.inventory.saveError"))
    } finally {
      setSaving(false)
    }
  }

  // The inventory also goes when its last member leaves. A module can refuse that.
  function deletionError(reason: unknown, fallbackKey: string) {
    if (getErrorCode(reason) === "purchases_inventory_kept") return t("settings.inventory.commercialPurchases")
    return reason instanceof Error ? reason.message : t(fallbackKey)
  }

  async function removeMember(user: InventoryUser) {
    if (!membership) return
    const name = user.name || user.username
    const leaves = user.uuid === ownUuid
    const things = (user.things ?? []).map((thing) => `- ${t(memberThingKeys(thing.kind), { count: thing.count })}`)
    const question = leaves
      ? t("roles.leaveConfirm", { name: membership.inventory.name })
      : t("settings.inventory.removeMemberConfirm", { name })
    if (!window.confirm([question, ...(things.length ? ["", t("roles.removing"), ...things] : [])].join("\n"))) return
    setSaving(true)
    try {
      const inventoryUuid = membership.inventory.uuid
      if (!await deleteOrConfirm((confirmed) => inventoryApi.removeMember(inventoryUuid, user.uuid, confirmed))) return
      if (leaves) {
        setAvailableInventories(getAvailableInventories().filter((inventory) => inventory.uuid !== inventoryUuid))
        navigate("/app/dashboard", { replace: true })
        return
      }
      await load()
    } catch (reason) {
      setError(deletionError(reason, "settings.inventory.saveError"))
    } finally {
      setSaving(false)
    }
  }

  async function deleteInventory() {
    if (!membership || !window.confirm(t("settings.inventory.deleteConfirm", { name: membership.inventory.name }))) return
    setSaving(true)
    try {
      if (!await deleteOrConfirm((confirmed) => inventoryApi.deleteInventory(membership.inventory.uuid, confirmed))) {
        setSaving(false)
        return
      }
      clearSelectedInventory()
      navigate("/app/dashboard", { replace: true })
    } catch (reason) {
      setError(deletionError(reason, "settings.inventory.deleteError"))
      setSaving(false)
    }
  }

  async function exportInventory() {
    if (!membership) return
    setExporting(true)
    setError("")
    try {
      await inventoryApi.exportInventoryCsv(membership.inventory.uuid, exportHistoryNames && can("inventory_history", membership.inventory.uuid))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("settings.inventory.exportError"))
    } finally {
      setExporting(false)
    }
  }

  const settingPages = getSettingPageRegistrations().filter((page) => enabledSettingModules.includes(page.module))
  // The settings from module.json are on the module's own settings page, or on one that core adds for them.
  const settingsOnlyModules = Object.entries(modulesWithSettings)
    .filter(([module]) => !settingPages.some((page) => page.module === module))
    .map(([module, name]) => ({ module, id: `module-${module}`, label: t(`modules.${module}.name`, { defaultValue: name }) }))

  // What each part needs. Admins see everything, others hardly more than the members.
  const sections = [
    { id: "general", action: "admin" as InventoryAction, label: t("settings.inventory.general"), description: t("settings.inventory.generalMenuDescription"), icon: Settings2 },
    { id: "label-codes", action: "admin" as InventoryAction, label: t("settings.inventory.labelCodes.title"), description: t("settings.inventory.labelCodes.description"), menuDescription: t("settings.inventory.labelCodes.menuDescription"), icon: QrCode },
    { id: "tags", action: "admin" as InventoryAction, label: t("settings.inventory.tags.title"), description: t("settings.inventory.tags.description"), menuDescription: t("settings.inventory.tags.menuDescription"), icon: Tags, count: tags.length },
    { id: "templates", action: "edit" as InventoryAction, label: t("templates.title"), description: t("templates.settingsDescription"), icon: LayoutTemplate },
    { id: "data", action: "edit" as InventoryAction, label: t("settings.inventory.manageInventoryData"), description: t("settings.inventory.dataMenuDescription"), icon: Database },
    { id: "history", action: "inventory_history" as InventoryAction, label: t("history.title"), description: t("history.description"), menuDescription: t("history.menuDescription"), icon: History },
    { id: "providers", action: "admin" as InventoryAction, label: t("settings.inventory.providers.title"), description: t("settings.inventory.providers.description"), menuDescription: t("settings.inventory.providers.menuDescription"), icon: Plug, count: providers.length },
    ...settingPages.map((page) => ({ id: page.path, action: page.action ?? "admin" as InventoryAction, label: t(page.titleKey), description: t(page.descriptionKey), icon: page.icon })),
    ...settingsOnlyModules.map(({ id, label }) => ({ id, action: "admin" as InventoryAction, label, description: t("settings.moduleSettings.description", { name: label }), icon: Blocks })),
    { id: "members", action: "read" as InventoryAction, label: t("settings.inventory.members"), description: t("settings.inventory.membersMenuDescription"), icon: Users, count: membership?.members.length ?? 0 },
    { id: "danger", action: "admin" as InventoryAction, label: t("settings.inventory.dangerZone"), description: t("settings.inventory.dangerMenuDescription"), icon: TriangleAlert },
  ].filter((item) => can(item.action, membership?.inventory.uuid))
  const currentSection = sections.find((item) => item.id === section)
  const currentSettingPage = settingPages.find((page) => page.path === section)
  // A module with several pages has the form on the first one.
  const moduleWithForm = settingsOnlyModules.find((item) => item.id === section)?.module
    ?? (currentSettingPage && currentSettingPage.module in modulesWithSettings
      && settingPages.find((page) => page.module === currentSettingPage.module) === currentSettingPage ? currentSettingPage.module : undefined)

  return (
    <BaseScreen title={t("settings.inventory.title")} description={membership?.inventory.name} headingless={Boolean(section)}>
      {error && <p className="mb-5 rounded-lg bg-destructive/10 p-3 text-sm text-destructive">{error}</p>}
      {loading ? <p className="text-sm text-muted-foreground">{t("settings.inventory.loading")}</p> : membership && (
        !section ? <>
          <SettingsMenu items={sections} ariaLabel={t("settings.inventory.title")} onSelect={(id) => navigate(`/app/inventory-settings/${id}`)} />
        </> : !currentSection ? <p className="text-sm text-muted-foreground">{t("settings.inventory.sectionNotFound")}</p> : <div className="flex flex-col gap-8">
          <Button type="button" variant="ghost" className="w-fit px-0" onClick={() => navigate("/app/inventory-settings")}><ArrowLeft />{t("settings.inventory.settingsOverview")}</Button>
          <header className="border-b pb-5">
            <h2 className="text-2xl font-semibold tracking-tight">{currentSection.label}</h2>
            <p className="mt-1 text-sm text-muted-foreground">{currentSection.description}</p>
          </header>
          {section === "general" && <div>
            <section className="mb-5">
              <div className="flex flex-col gap-4 lg:flex-row lg:gap-8">
                <div>
                  <label htmlFor="inventoryName" className="text-sm text-muted-foreground">{t("settings.inventory.name")}</label>
                  <br />
                  <Input value={inventoryName} onChange={(event) => { setInventoryName(event.target.value); setNameChanged(true) }} className="w-64" />
                </div>
                <div className="w-full max-w-xs">
                  <label htmlFor="inventoryTimeZone" className="text-sm text-muted-foreground">{t("settings.inventory.timeZone")}</label>
                  <select
                    id="inventoryTimeZone"
                    className="h-9 w-full rounded-lg border bg-background px-2 text-sm text-foreground"
                    value={membership.inventory.time_zone}
                    disabled={saving}
                    onChange={(event) => void saveTimeZone(event.target.value)}
                  >
                    <option value="">{t("settings.inventory.timeZoneOfMember")}</option>
                    {timeZoneChoices(membership.inventory.time_zone).map((zone) => <option key={zone} value={zone}>{zone}</option>)}
                  </select>
                  <p className="mt-1 text-sm text-muted-foreground">{t("settings.inventory.timeZoneHint")}</p>
                </div>
                {isAdmin && <div className="w-full max-w-md">
                  <label htmlFor="inventoryId" className="text-sm text-muted-foreground">{t("settings.inventory.inventoryId")}</label>
                  <div className="flex gap-2">
                    <Input id="inventoryId" value={membership.inventory.uuid} readOnly className="font-mono text-xs" />
                    <Button type="button" variant="outline" size="icon" aria-label={t("settings.inventory.copyInventoryId")} onClick={() => void navigator.clipboard?.writeText(membership.inventory.uuid)}><Copy /></Button>
                  </div>
                </div>}
              </div>
            </section>
          </div>}

            {section === "label-codes" && <section id="label-codes" className="grid gap-3">
              <label className="grid w-64 gap-1.5 text-sm text-muted-foreground">
                {t("settings.inventory.labelCodes.grouping")}
                <select
                  className="h-9 w-full rounded-lg border bg-background px-2 font-mono text-foreground"
                  value={membership.inventory.label_code_grouping}
                  disabled={saving}
                  onChange={(event) => void saveLabelCodeGrouping(event.target.value as LabelCodeGrouping)}
                >
                  {LABEL_CODE_GROUPINGS.map((grouping) => <option key={grouping} value={grouping}>{formatLabelCode("G65JJKSJ", grouping)}</option>)}
                </select>
              </label>
            </section>}

            {section === "data" && <section className="grid gap-6">
              <div className="gap-3 flex justify-between items-center sm:flex-wrap mb-5">
                <div>
                  <h2 className="text-xl font-semibold">{t("settings.inventory.exportTitle")}</h2>
                  <p className="text-sm text-muted-foreground">{t("settings.inventory.exportDescription")}</p>
                  {can("inventory_history", membership.inventory.uuid) && <label className="mt-2 flex items-center gap-2 text-sm">
                    <input type="checkbox" checked={exportHistoryNames} onChange={(event) => setExportHistoryNames(event.target.checked)} />
                    {t("history.exportNames")}
                  </label>}
                </div>
                <div className="flex justify-end">
                  <Button type="button" variant="outline" onClick={() => void exportInventory()} disabled={exporting}>
                    <Download /> {exporting ? t("settings.inventory.exporting") : t("settings.inventory.exportCsv")}
                  </Button>
                </div>
              </div>
              {can("admin", membership.inventory.uuid) && <InventoryImportSection inventoryUuid={membership.inventory.uuid} />}
            </section>}

            {section === "templates" && <TemplatesSection key={membership.inventory.uuid} inventoryUuid={membership.inventory.uuid} />}

            {section === "history" && <InventoryHistorySection key={membership.inventory.uuid} inventoryUuid={membership.inventory.uuid} />}

            {section === "tags" && (
              <section className="grid max-w-2xl gap-5">
                <div className="grid gap-2 sm:grid-cols-[1fr_auto_auto]">
                  <Input
                    value={tagName}
                    onChange={(event) => setTagName(event.target.value)}
                    placeholder={t("settings.inventory.tags.namePlaceholder")}
                    aria-label={t("settings.inventory.tags.nameLabel")}
                  />
                  <input
                    type="color"
                    value={tagColor}
                    onChange={(event) => setTagColor(event.target.value)}
                    aria-label={t("settings.inventory.tags.colorLabel")}
                    className="h-10 w-14 cursor-pointer rounded-md border bg-background p-1"
                  />
                  <div className="flex gap-2">
                    <Button
                      type="button"
                      variant="outline"
                      onClick={() => {
                        const colorValue = Math.floor(Math.random() * 0xffffff)
                          .toString(16)
                          .padStart(6, "0")
                        setTagColor(`#${colorValue}`)
                      }}
                    >
                      {t("settings.inventory.tags.randomColor")}
                    </Button>
                    <Button
                      type="button"
                      onClick={() => void saveTag()}
                      disabled={saving || !tagName.trim()}
                    >
                      <Plus />
                      {editingTag
                        ? t("settings.inventory.tags.save")
                        : t("settings.inventory.tags.create")}
                    </Button>
                  </div>
                </div>

                <div className="grid gap-2">
                  {tags.map((tag) => (
                    <div
                      key={tag.uuid}
                      className="flex items-center gap-3 rounded-lg border p-3"
                    >
                      <span
                        className="size-4 rounded-full"
                        style={{ backgroundColor: tag.color }}
                      />
                      <span className="flex-1">{tag.name}</span>
                      <code className="text-xs text-muted-foreground">
                        {tag.color}
                      </code>
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        onClick={() => {
                          setEditingTag(tag.uuid)
                          setTagName(tag.name)
                          setTagColor(tag.color)
                        }}
                      >
                        {t("settings.inventory.tags.edit")}
                      </Button>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon-sm"
                        onClick={() => void deleteTag(tag.uuid)}
                        aria-label={t("settings.inventory.tags.delete")}
                      >
                        <Trash2 className="text-destructive" />
                      </Button>
                    </div>
                  ))}
                  {tags.length === 0 && (
                    <p className="text-sm text-muted-foreground">
                      {t("settings.inventory.tags.empty")}
                    </p>
                  )}
                </div>
              </section>
            )}

            {section === "providers" && <section id="third-party-providers" className="grid gap-4">
              {providers.map((configured) => <div key={configured.uuid} className="flex items-center justify-between rounded-lg bg-muted/30 px-4 py-3"><div className="flex items-center gap-3">{configured.has_api_key && <KeyRound className="size-4" />}<div><p className="font-medium">{configured.name} · {configurations.find((item) => item.provider === configured.provider && item.type === configured.type)?.display_name ?? configured.provider}</p><p className="text-xs text-muted-foreground">{configurations.find((item) => item.provider === configured.provider && item.type === configured.type)?.type_label ?? configured.type}{configured.has_api_key ? ` · ${t("settings.inventory.providers.keySaved")}` : ""}</p></div></div><Button type="button" variant="ghost" size="icon-sm" aria-label={t("settings.inventory.providers.remove")} disabled={saving} onClick={() => void removeProvider(configured.uuid)}><Trash2 className="text-destructive" /></Button></div>)}
              
              <div className="grid gap-3 sm:grid-cols-[1.2fr_1fr_1.5fr_auto]">
                <Combobox<ThirdPartyProviderConfiguration>
                  items={providerConfigurationGroups}
                  value={configurations[configurationIndex] ?? null}
                  onValueChange={(configuration) => {
                    if (!configuration) return
                    setConfigurationIndex(configurations.indexOf(configuration))
                    setProviderKey("")
                    setProviderModel(configuration.default_model ?? "")
                  }}
                  itemToStringValue={(configuration) => `${configuration.provider}:${configuration.type}`}
                  itemToStringLabel={(configuration) => configuration.display_name}
                  disabled={configurations.length === 0 || saving}
                >
                  <ComboboxInput className="h-9 w-full" aria-label={t("settings.inventory.providers.configurationLabel")} placeholder={t("settings.inventory.providers.configurationLabel")} />
                  <ComboboxContent>
                    <ComboboxEmpty>{t("settings.inventory.providers.noConfigurations")}</ComboboxEmpty>
                    <ComboboxList>
                      {(group) => <ComboboxGroup key={group.label} items={group.items}>
                        <ComboboxLabel>{group.label}</ComboboxLabel>
                        <ComboboxCollection>
                          {(configuration) => <ComboboxItem key={`${configuration.provider}:${configuration.type}`} value={configuration}>{configuration.display_name}</ComboboxItem>}
                        </ComboboxCollection>
                      </ComboboxGroup>}
                    </ComboboxList>
                  </ComboboxContent>
                </Combobox>

                <Input aria-label={t("settings.inventory.providers.nameLabel")} value={providerName} onChange={(event) => setProviderName(event.target.value)} placeholder={t("settings.inventory.providers.namePlaceholder")} />
                {configurations[configurationIndex]?.requires_api_key && <Input aria-label={t("settings.inventory.providers.keyLabel")} type="password" autoComplete="new-password" value={providerKey} onChange={(event) => setProviderKey(event.target.value)} placeholder={t("settings.inventory.providers.keyPlaceholder")} />}
                {configurations[configurationIndex]?.requires_model && <Input aria-label={t("settings.inventory.providers.modelLabel")} value={providerModel} onChange={(event) => setProviderModel(event.target.value)} placeholder={t("settings.inventory.providers.modelPlaceholder")} />}
                <Button type="button" onClick={() => void saveProvider()} disabled={saving || !providerName.trim() || !configurations[configurationIndex] || (configurations[configurationIndex]?.requires_api_key && !providerKey.trim()) || (configurations[configurationIndex]?.requires_model && !providerModel.trim())}><Plus />{t("settings.inventory.providers.addProvider")}</Button>
                {configurations[configurationIndex]?.provider === "ollama" && <p className="text-sm text-muted-foreground sm:col-span-full">{t("settings.inventory.providers.ollamaUrlNotice")}</p>}

              </div>
            </section>}
            {moduleWithForm && <ModuleSettingsForm key={`${moduleWithForm}:${membership.inventory.uuid}`} module={moduleWithForm} inventoryUuid={membership.inventory.uuid} />}
            {currentSettingPage && <currentSettingPage.component inventoryUuid={membership.inventory.uuid} />}

            {section === "members" && <MembersSection
              key={membership.inventory.uuid}
              membership={membership}
              ownUuid={ownUuid}
              saving={saving}
              onAdd={addMember}
              onRemove={(user) => void removeMember(user)}
              onReload={load}
            />}
          {section === "danger" && <section className="rounded-xl border border-destructive/40 p-5">
            <div className="flex flex-col items-start gap-3 lg:flex-row lg:items-center lg:justify-between">
              <div className="flex min-w-0 flex-wrap items-center gap-3 lg:flex-nowrap">
                <TriangleAlert className="size-5 shrink-0 text-destructive" />
                <h2 className="font-semibold text-destructive">{t("settings.inventory.dangerZone")}</h2>
                <p className="min-w-0 text-sm wrap-anywhere text-muted-foreground">{t("settings.inventory.deleteConfirm", { name: membership.inventory.name })}</p>
              </div>
              {(!membership.inventory.oidc_managed || isAdmin) && <Button variant="destructive" className="px-10" onClick={() => void deleteInventory()} disabled={saving}>{t("settings.inventory.deleteInventory")}</Button>}
            </div>
            {membership.inventory.oidc_managed && <p className="mt-3 text-sm text-muted-foreground">{t(isAdmin ? "settings.inventory.deleteManagedAdminWarning" : "settings.inventory.deleteManagedHint")}</p>}
          </section>}
        </div>
      )}
    </BaseScreen>
  )
}
