import { useCallback, useEffect, useState, type ReactNode } from "react"
import { useTranslation } from "react-i18next"
import { Download, Trash2, TriangleAlert } from "lucide-react"

import { RestartNotice } from "@/components/settings/RestartNotice"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { FieldLabel } from "@/components/ui/field"
import { Switch } from "@/components/ui/switch"
import { ApiError } from "@/utils/api/base"
import {
  getExternalModules,
  getModuleCatalog,
  installModule,
  removeModule,
  type CatalogModule,
  type ExternalModulesStatus,
  type InstalledModule,
  type ModuleCatalog,
} from "@/utils/api/external-modules"
import type { ModuleUse } from "@/utils/api/modules"

/** Between two questions about a running installation. */
const PAUSE = 2000

function Warning({ children }: { children: ReactNode }) {
  return (
    <p className="flex items-start gap-2 rounded-xl border border-destructive/40 bg-destructive/10 p-3 text-sm">
      <TriangleAlert className="mt-0.5 size-4 shrink-0 text-destructive" /><span className="min-w-0 break-words">{children}</span>
    </p>
  )
}

/** Installs, updates and removes modules from outside of the image. Shows nothing on instances without any. */
export function ExternalModules({ enabledModules, moduleName }: { enabledModules: string[]; moduleName: (name: string) => string | undefined }) {
  const { t, i18n } = useTranslation()
  const [status, setStatus] = useState<ExternalModulesStatus | null>(null)
  const [catalog, setCatalog] = useState<ModuleCatalog | null>(null)
  const [catalogError, setCatalogError] = useState<unknown>(null)
  const [actionError, setActionError] = useState<unknown>(null)
  const [installing, setInstalling] = useState<CatalogModule | null>(null)
  const [removing, setRemoving] = useState<InstalledModule | null>(null)
  const [deleteTables, setDeleteTables] = useState(false)
  const [busy, setBusy] = useState(false)

  const loadCatalog = useCallback(() => getModuleCatalog().then(
    (loaded) => { setCatalog(loaded); setCatalogError(null) },
    (reason: unknown) => { setCatalog(null); setCatalogError(reason) },
  ), [])

  useEffect(() => {
    let active = true
    void getExternalModules().then(async (loaded) => {
      if (!active) return
      setStatus(loaded)
      if (!loaded.catalog) return
      await loadCatalog()
      // The catalog may have withdrawn an installed version.
      const updated = await getExternalModules()
      if (active) setStatus(updated)
    }).catch(() => undefined)
    return () => { active = false }
  }, [loadCatalog])

  const running = status?.job?.state === "running"
  useEffect(() => {
    if (!running) return
    const timer = window.setInterval(() => {
      void getExternalModules().then((loaded) => {
        setStatus(loaded)
        if (loaded.job?.state !== "running") void loadCatalog()
      }).catch(() => undefined)
    }, PAUSE)
    return () => window.clearInterval(timer)
  }, [running, loadCatalog])

  if (!status || (!status.catalog && status.installed.length === 0)) return null

  const errorText = (code: string) => t(`settings.admin.externalModules.errors.${code}`, { defaultValue: t("settings.admin.externalModules.failed") })
  const reasonText = (reason: unknown) =>
    errorText(reason instanceof ApiError ? String((reason.payload as { code?: string } | null)?.code) : "")
  // A module that isn't running only has its technical name here, the catalog knows the right one.
  const label = (name: string) => {
    const running = moduleName(name)
    return running && running !== name ? running : catalog?.modules.find((module) => module.name === name)?.label ?? running ?? name
  }

  async function run(action: () => Promise<unknown>) {
    setBusy(true)
    setActionError(null)
    try {
      await action()
    } catch (reason) {
      setActionError(reason)
    } finally {
      setInstalling(null)
      setRemoving(null)
      setBusy(false)
      setStatus(await getExternalModules().catch(() => status))
    }
  }

  const job = status.job
  const showsJob = job && (job.state !== "done" || status.restart_needed)

  return (
    <section className="grid gap-6 border-b pb-7" aria-label={t("settings.admin.externalModules.title")}>
      <div>
        <h2 className="font-semibold">{t("settings.admin.externalModules.title")}</h2>
        <p className="text-sm text-muted-foreground">{t("settings.admin.externalModules.description")}</p>
      </div>

      {status.restart_needed && <RestartNotice start={status.start} disabled={busy || running} reasonText={reasonText} />}
      {actionError !== null && <p role="alert" className="text-sm text-destructive">{reasonText(actionError)}</p>}
      {showsJob && <div role="status" className="grid gap-2 text-sm">
        <p className={job.state === "failed" ? "text-destructive" : undefined}>
          {job.state === "running"
            ? t(`settings.admin.externalModules.steps.${job.step}`, { name: label(job.name), version: job.version })
            : job.state === "done"
              ? t("settings.admin.externalModules.done", { name: label(job.name), version: job.version })
              : t("settings.admin.externalModules.notInstalled", { name: label(job.name), version: job.version, reason: errorText(job.error?.code ?? "") })}
        </p>
        {job.error?.detail && <pre className="max-h-48 overflow-auto rounded-xl border bg-muted/20 p-3 text-xs whitespace-pre-wrap break-words">{job.error.detail}</pre>}
      </div>}

      {status.installed.length > 0 && <div className="grid gap-3">
        <h3 className="text-sm font-semibold">{t("settings.admin.externalModules.installed")}</h3>
        <ul className="grid gap-3">
          {status.installed.map((module) => {
            const enabled = enabledModules.includes(module.name)
            return (
              <li key={module.name} className="grid gap-2 rounded-xl border p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="min-w-0">
                    <p className="font-medium break-words">{label(module.name)}</p>
                    <p className="text-sm text-muted-foreground">
                      {module.version === null
                        ? t("settings.admin.externalModules.removed")
                        : t("settings.admin.externalModules.version", { version: module.version })}
                      {module.version !== null && module.running_version !== module.version
                        && ` · ${module.running_version ? t("settings.admin.externalModules.stillRunning", { version: module.running_version }) : t("settings.admin.externalModules.notRunning")}`}
                    </p>
                  </div>
                  {module.version !== null && <Button type="button" variant="outline" size="sm" disabled={busy || running || enabled} onClick={() => { setDeleteTables(false); setRemoving(module) }}>
                    <Trash2 />{t("settings.admin.externalModules.remove")}
                  </Button>}
                </div>
                {module.version !== null && enabled && <p className="text-sm text-muted-foreground">{t("settings.admin.externalModules.disableFirst")}</p>}
                {module.withdrawn !== null && <Warning>
                  {t("settings.admin.externalModules.withdrawn")}{module.withdrawn && ` ${t("settings.admin.externalModules.withdrawnReason", { reason: module.withdrawn })}`}
                </Warning>}
              </li>
            )
          })}
        </ul>
      </div>}

      {status.catalog && <div className="grid gap-3">
        <div>
          <h3 className="text-sm font-semibold">{t("settings.admin.externalModules.catalog")}</h3>
          {catalog?.created && <p className="text-sm text-muted-foreground">
            {t("settings.admin.externalModules.signedOn", { date: new Date(`${catalog.created}T00:00`).toLocaleDateString(i18n.language, { dateStyle: "medium" }) })}
          </p>}
        </div>
        {catalogError !== null
          ? <p role="alert" className="text-sm text-destructive">{reasonText(catalogError)}</p>
          : catalog === null
            ? <p className="text-sm text-muted-foreground">{t("settings.admin.externalModules.loading")}</p>
            : catalog.modules.length === 0 && <p className="text-sm text-muted-foreground">{t("settings.admin.externalModules.empty")}</p>}
        <ul className="grid gap-3">
          {catalog?.modules.map((module) => (
            <li key={module.name} className="grid gap-2 rounded-xl border p-4">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                  <p className="font-medium break-words">{label(module.name)}</p>
                  <ModuleDetails module={module} />
                </div>
                {module.installed_version === null || module.is_update || module.is_repair
                  ? <Button type="button" size="sm" disabled={busy || running || module.problem !== null} onClick={() => setInstalling(module)}>
                    <Download />{module.is_update ? t("settings.admin.externalModules.update", { version: module.version }) : t(module.is_repair ? "settings.admin.externalModules.installAgain" : "settings.admin.externalModules.install")}
                  </Button>
                  : <span className="text-sm text-muted-foreground">{t("settings.admin.externalModules.isInstalled")}</span>}
              </div>
              {module.description && <p className="text-sm">{module.description}</p>}
              {module.problem && <p className="text-sm font-semibold text-destructive">{t(`settings.admin.externalModules.problems.${module.problem.code}`, { defaultValue: t("settings.admin.externalModules.failed") })}</p>}
            </li>
          ))}
        </ul>
      </div>}

      <Dialog open={installing !== null} onOpenChange={(open) => { if (!open && !busy) setInstalling(null) }}>
        {installing && <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-lg">
          <DialogHeader>
            <DialogTitle className="pr-8">{t(installing.is_update ? "settings.admin.externalModules.updateTitle" : "settings.admin.externalModules.installTitle", { name: label(installing.name), version: installing.version })}</DialogTitle>
            <DialogDescription>{installing.description}</DialogDescription>
          </DialogHeader>
          <ModuleDetails module={installing} />
          {installing.uses.length > 0 && <Uses uses={installing.uses} newUses={installing.new_uses} />}
          <Warning>{t("settings.admin.externalModules.warning")}</Warning>
          <DialogFooter>
            <Button type="button" variant="outline" disabled={busy} onClick={() => setInstalling(null)}>{t("settings.admin.externalModules.cancel")}</Button>
            <Button type="button" disabled={busy} onClick={() => void run(() => installModule(installing.name, installing.version))}>
              {t(installing.is_update ? "settings.admin.externalModules.updateConfirm" : "settings.admin.externalModules.install")}
            </Button>
          </DialogFooter>
        </DialogContent>}
      </Dialog>

      <Dialog open={removing !== null} onOpenChange={(open) => { if (!open && !busy) setRemoving(null) }}>
        {removing && <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle className="pr-8">{t("settings.admin.externalModules.removeTitle", { name: label(removing.name) })}</DialogTitle>
            <DialogDescription>{t("settings.admin.externalModules.removeDescription")}</DialogDescription>
          </DialogHeader>
          {removing.running_version !== null && <FieldLabel className="flex-row items-center gap-3 text-sm font-normal">
            <Switch checked={deleteTables} disabled={busy} onCheckedChange={setDeleteTables} />{t("settings.admin.externalModules.deleteData")}
          </FieldLabel>}
          {deleteTables && <Warning>{t("settings.admin.externalModules.deleteDataWarning")}</Warning>}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={busy} onClick={() => setRemoving(null)}>{t("settings.admin.externalModules.cancel")}</Button>
            <Button type="button" variant="destructive" disabled={busy} onClick={() => void run(() => removeModule(removing.name, deleteTables))}>
              {t(deleteTables ? "settings.admin.externalModules.removeWithData" : "settings.admin.externalModules.remove")}
            </Button>
          </DialogFooter>
        </DialogContent>}
      </Dialog>
    </section>
  )
}

function ModuleDetails({ module }: { module: CatalogModule }) {
  const { t } = useTranslation()
  return (
    <p className="text-sm text-muted-foreground">
      {t("settings.admin.externalModules.version", { version: module.version })}
      {` · ${t("settings.admin.modules.external.license", { license: module.license })}`}
      {module.source && <>{" · "}<a href={module.source} target="_blank" rel="noopener noreferrer" className="underline underline-offset-4">{t("settings.admin.modules.external.source")}</a></>}
    </p>
  )
}

function Uses({ uses, newUses }: { uses: ModuleUse[]; newUses: ModuleUse[] }) {
  const { t } = useTranslation()
  return (
    <ul className="list-disc pl-5 text-sm">
      {uses.map((use) => (
        <li key={use} className={use === "public-page" || use === "outbound" ? "font-semibold" : undefined}>
          {t(`settings.admin.modules.uses.${use}`)}{newUses.includes(use) && ` ${t("settings.admin.externalModules.newUse")}`}
        </li>
      ))}
    </ul>
  )
}
