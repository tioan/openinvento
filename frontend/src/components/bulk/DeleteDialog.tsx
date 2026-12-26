import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"

import type { EntryType, ListActionProps } from "@/slots/slot-manager"
import { bulkApi, type DeletionCheck } from "@/utils/api/bulk"
import { entryUseLines } from "@/utils/delete-in-use"
import { BulkDialog } from "./BulkDialog"
import { SelectField } from "./SelectField"

const TYPES: EntryType[] = ["area", "shelf", "box", "article"]

/** Deletes the selected entries, after showing what goes with them and what of it is still in use. */
export function DeleteDialog({ entries, onClose, onDeselect }: ListActionProps) {
  const { t } = useTranslation()
  const hasBoxes = entries.some(({ type }) => type === "box")
  const areaCount = entries.filter(({ type }) => type === "area").length
  const hasAreas = areaCount > 0
  const [keepsBoxContents, setKeepsBoxContents] = useState(hasBoxes)
  const [wantsAreaContents, setWantsAreaContents] = useState(hasAreas)
  // Not at the top level with shelves or boxes in it. The check says so.
  const [areasCanKeep, setAreasCanKeep] = useState(true)
  const keepsAreaContents = wantsAreaContents && areasCanKeep
  const [check, setCheck] = useState<DeletionCheck | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [confirmed, setConfirmed] = useState(false)
  const [error, setError] = useState("")

  // The list can load again while the dialog is open. Only other entries need a new check.
  const key = entries.map(({ uuid }) => uuid).join()
  useEffect(() => {
    let active = true
    bulkApi.checkDeletion(key.split(","), { boxes: keepsBoxContents, areas: keepsAreaContents }).then(
      (loaded) => {
        if (!active) return
        const possible = loaded.can_keep_area_contents !== false
        setAreasCanKeep(possible)
        // Asked again without keeping them, so these numbers don't count.
        if (keepsAreaContents && !possible) return
        setCheck(loaded)
        setError("")
      },
      (reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : t("bulk.failed")) },
    )
    return () => { active = false; setCheck(null); setConfirmed(false) }
  }, [key, keepsBoxContents, keepsAreaContents, attempt, t])

  const uses = check ? entryUseLines(check.uses) : []
  async function submit() {
    if (!check) throw new Error(t("bulk.failed"))
    try {
      return await bulkApi.remove(entries, check.count, { boxes: keepsBoxContents, areas: keepsAreaContents }, confirmed)
    } catch (reason) {
      // Something changed since the check, so the numbers are new.
      setAttempt((current) => current + 1)
      throw reason
    }
  }

  return (
    <BulkDialog
      title={t("bulk.delete.title")}
      description={t("bulk.delete.description", { count: entries.length })}
      submitLabel={check ? t("bulk.delete.submit", { count: check.count }) : t("actions.delete")}
      loadError={error}
      disabled={!check || (uses.length > 0 && !confirmed)}
      destructive
      endsSelection
      submit={submit}
      onClose={onClose}
      onDeselect={onDeselect}
    >
      {hasAreas && (areasCanKeep
        ? <SelectField label={t("bulk.delete.areaContents")} value={keepsAreaContents ? "keep" : "delete"} onChange={(value) => setWantsAreaContents(value === "keep")}>
          <option value="keep">{t("bulk.delete.keepInArea")}</option>
          <option value="delete">{t("bulk.delete.withContents")}</option>
        </SelectField>
        : <p className="text-sm text-muted-foreground">{t(areaCount > 1 ? "bulk.delete.areasCannotKeep" : "areas.deleteDialog.cannotKeep")}</p>)}
      {hasBoxes && <SelectField label={t("bulk.delete.contents")} value={keepsBoxContents ? "keep" : "delete"} onChange={(value) => setKeepsBoxContents(value === "keep")}>
        <option value="keep">{t("bulk.delete.keep")}</option>
        <option value="delete">{t("bulk.delete.withContents")}</option>
      </SelectField>}
      {!check && !error && <p className="text-sm text-muted-foreground">{t("bulk.loading")}</p>}
      {check && <div className="grid gap-1 text-sm">
        <p>{t("bulk.delete.count", { types: TYPES.filter((type) => check.by_type[type]).map((type) => t(`bulk.delete.types.${type}`, { count: check.by_type[type] })).join(", ") })}</p>
        {check.nested > 0 && <p>{t("bulk.delete.nested", { count: check.nested })}</p>}
      </div>}
      {uses.length > 0 && <div className="grid gap-2 rounded-lg border border-destructive/40 p-3 text-sm wrap-anywhere">
        <p className="font-medium">{t("deleteInUse.title")}</p>
        <ul className="grid list-disc gap-1 pl-5">{uses.map((line) => <li key={line}>{line}</li>)}</ul>
        <label className="flex items-start gap-2">
          <input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} className="mt-0.5 size-4 shrink-0 accent-destructive" />
          {t("bulk.delete.confirm")}
        </label>
      </div>}
    </BulkDialog>
  )
}
