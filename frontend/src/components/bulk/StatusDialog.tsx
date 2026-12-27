import { useEffect, useMemo, useState } from "react"
import { useTranslation } from "react-i18next"

import { SearchableOptionPicker } from "@/components/inventory/searchable-option-picker"
import { Input } from "@/components/ui/input"
import { useLoaded } from "@/hooks/use-loaded"
import type { ListActionProps } from "@/slots/slot-manager"
import { bulkApi, type StatusCheck, type StatusContents } from "@/utils/api/bulk"
import type { InventoryEntry } from "@/utils/api/inventory"
import { entryUseLines } from "@/utils/delete-in-use"
import { ENTRY_STATUSES, isArchivedStatus, today, type EntryStatus } from "@/utils/entry-status"
import { BulkDialog } from "./BulkDialog"
import { loadPlaces, placeOptions } from "./places"
import { SelectField } from "./SelectField"

type Props = ListActionProps & {
  /** The status that is chosen when the dialog opens. */
  initial?: EntryStatus
  /** What a single entry has now. */
  current?: Pick<InventoryEntry, "status" | "status_on" | "status_note">
}

/** Says what became of entries: broken, lost, sold and so on, or back to active. For one entry and for a selection. */
export function StatusDialog({ entries, initial, current, onClose, onDeselect }: Props) {
  const { t } = useTranslation()
  const [status, setStatus] = useState<EntryStatus | "">(initial ?? "")
  // Empty means today for what is archived. Something broken can be without a date.
  const [date, setDate] = useState<string | null>(current?.status_on ?? null)
  const [note, setNote] = useState(current?.status_note ?? "")
  const [chosenContents, setChosenContents] = useState<StatusContents | null>(null)
  const [place, setPlace] = useState("")
  const [loaded, setLoaded] = useState<{ request: string; check: StatusCheck } | null>(null)
  const [failed, setFailed] = useState<{ request: string; message: string } | null>(null)
  const [confirmed, setConfirmed] = useState("")
  const [attempt, setAttempt] = useState(0)

  const archives = status !== "" && isArchivedStatus(status)
  // What was archived together with a place comes back with it. Otherwise the contents stay as they are.
  const contents = chosenContents ?? (status === "active" ? "along" : "move_up")
  const shownDate = date ?? (archives ? today() : "")

  // The list can load again while the dialog is open. Only other entries or another choice need a new check.
  const request = JSON.stringify([entries.map(({ uuid }) => uuid), status, contents, attempt])
  useEffect(() => {
    const [uuids, wanted, choice] = JSON.parse(request) as [string[], EntryStatus | "", StatusContents]
    if (!wanted) return
    let active = true
    bulkApi.checkStatus(uuids, wanted, choice).then(
      (check) => {
        if (!active) return
        // The contents can't be where the place is, so there is nothing to choose.
        if (check.inside > 0 && !check.can_move_up && choice === "move_up") setChosenContents("along")
        else setLoaded({ request, check })
      },
      (reason: unknown) => { if (active) setFailed({ request, message: reason instanceof Error ? reason.message : t("bulk.failed") }) },
    )
    return () => { active = false }
  }, [request, t])

  const check = loaded?.request === request ? loaded.check : null
  const error = failed?.request === request ? failed.message : ""
  const uses = check ? entryUseLines(check.uses) : []
  const promises = check ? entryUseLines(check.promises) : []
  const isConfirmed = confirmed === request
  const needsPlace = (check?.need_place.length ?? 0) > 0

  async function submit() {
    if (!check || !status) throw new Error(t("bulk.failed"))
    try {
      return await bulkApi.changeStatus(entries, {
        status, contents, include_busy: isConfirmed,
        ...(status !== "active" && { date: shownDate || null, note: note.trim() }),
        ...(needsPlace && { parent: place }),
      })
    } catch (reason) {
      // Something changed since the check.
      setAttempt((number) => number + 1)
      throw reason
    }
  }

  return (
    <BulkDialog
      title={t("entryStatus.change")}
      description={entries.length === 1 ? entries[0].name : t("entryStatus.description", { count: entries.length })}
      submitLabel={t(archives ? "entryStatus.archive" : "actions.save")}
      loadError={error}
      // With several entries the server says which ones have to leave the selection.
      disabled={!check || (promises.length > 0 && entries.length === 1) || (uses.length > 0 && !isConfirmed) || (needsPlace && !place)}
      endsSelection
      submit={submit}
      onClose={onClose}
      onDeselect={onDeselect}
    >
      <SelectField label={t("entryStatus.status")} value={status} onChange={(value) => { setStatus(value as EntryStatus); setChosenContents(null) }}>
        <option value="" disabled>{t("entryStatus.choose")}</option>
        {ENTRY_STATUSES.map((name) => <option key={name} value={name}>{t(`entryStatus.names.${name}`)}</option>)}
      </SelectField>
      {status && <p className="text-sm text-muted-foreground">{t(`entryStatus.hints.${archives ? "archived" : status}`)}</p>}
      {status && status !== "active" && <>
        <label className="grid gap-1.5 text-sm font-medium">
          {t("entryStatus.date")}
          <Input type="date" value={shownDate} onChange={(event) => setDate(event.target.value)} />
        </label>
        <label className="grid gap-1.5 text-sm font-medium">
          {t("entryStatus.note")}
          <Input value={note} maxLength={500} placeholder={t("entryStatus.notePlaceholder")} onChange={(event) => setNote(event.target.value)} />
        </label>
      </>}
      {status && !check && !error && <p className="text-sm text-muted-foreground">{t("bulk.loading")}</p>}
      {check && check.inside > 0 && (archives && !check.can_move_up
        ? <p className="text-sm">{t("entryStatus.contents.onlyAlong", { count: check.inside })}</p>
        : <SelectField label={t(archives ? "entryStatus.contents.label" : "entryStatus.contents.labelBack", { count: check.inside })} value={contents} onChange={(value) => setChosenContents(value as StatusContents)}>
          <option value="move_up">{t(archives ? "entryStatus.contents.moveUp" : "entryStatus.contents.leave")}</option>
          <option value="along">{t("entryStatus.contents.along")}</option>
        </SelectField>)}
      {check && needsPlace && <PlaceField needed={check.need_place} moving={entries.map(({ uuid }) => uuid)} value={place} onChange={setPlace} />}
      {promises.length > 0 && <div role="alert" className="grid gap-2 rounded-lg border border-destructive/40 p-3 text-sm wrap-anywhere">
        <p className="font-medium">{t("apiErrors.entriesPromised")}</p>
        <ul className="grid list-disc gap-1 pl-5">{promises.map((line) => <li key={line}>{line}</li>)}</ul>
      </div>}
      {uses.length > 0 && <div className="grid gap-2 rounded-lg border border-destructive/40 p-3 text-sm wrap-anywhere">
        <p className="font-medium">{t("deleteInUse.title")}</p>
        <ul className="grid list-disc gap-1 pl-5">{uses.map((line) => <li key={line}>{line}</li>)}</ul>
        <label className="flex items-start gap-2">
          <input type="checkbox" checked={isConfirmed} onChange={(event) => setConfirmed(event.target.checked ? request : "")} className="mt-0.5 size-4 shrink-0 accent-primary" />
          {t("entryStatus.confirm")}
        </label>
      </div>}
    </BulkDialog>
  )
}

type PlaceFieldProps = { needed: StatusCheck["need_place"]; moving: string[]; value: string; onChange: (place: string) => void }

/** For what becomes active again, but was in something that is archived or deleted by now. */
function PlaceField({ needed, moving, value, onChange }: PlaceFieldProps) {
  const { t } = useTranslation()
  const { data: places, error } = useLoaded(loadPlaces)
  const options = useMemo(() => placeOptions(places ?? [], needed.map(({ type }) => type), new Set(moving)), [places, needed, moving])
  return <>
    <p className="text-sm">{t("entryStatus.needPlace", { names: needed.map(({ name }) => name).join(", ") })}</p>
    <SearchableOptionPicker
      label={t("bulk.move.place")}
      placeholder={t("bulk.move.search")}
      emptyLabel={error || t(places ? "bulk.move.none" : "bulk.loading")}
      options={options}
      value={options.some(({ id }) => id === value) ? value : t("bulk.move.choose")}
      onChange={onChange}
    />
  </>
}
