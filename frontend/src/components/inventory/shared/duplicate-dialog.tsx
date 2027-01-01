import { useEffect, useRef, useState, type FormEvent } from "react"
import { Trash2 } from "lucide-react"
import { useTranslation } from "react-i18next"
import { Link, useNavigate } from "react-router"
import { askConfirm } from "@/components/confirm/confirm"
import { InventoryModal } from "@/components/inventory/shared/inventory-modal"
import { Button } from "@/components/ui/button"
import { useCan } from "@/hooks/use-can"
import { inventoryApi, type DuplicateContents, type DuplicatePreview, type EntryCopy, type InventoryEntry } from "@/utils/api/inventory"
import { ENTRY_PATHS } from "@/utils/entry-path"
import type { PrintRequest } from "@/utils/scan-actions"
import { deleteOrConfirm } from "@/utils/delete-in-use"

const NAME_MAX_LENGTH = 255
const MAX_COPIES = 50

type Original = Pick<InventoryEntry, "uuid" | "name" | "type">

/** Asks how to duplicate an entry, creates the copies and opens the copy, or lists several. Closed while entry is null. */
export function DuplicateDialog({ entry, onClose }: { entry: Original | null; onClose: () => void }) {
  // Mounted again each time it opens, so that it starts with the defaults.
  return entry && <OpenDuplicateDialog entry={entry} onClose={onClose} />
}

function OpenDuplicateDialog({ entry, onClose }: { entry: Original; onClose: () => void }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [count, setCount] = useState("1")
  const [typedName, setTypedName] = useState<string | null>(null)
  const [contents, setContents] = useState<DuplicateContents>("none")
  const [photos, setPhotos] = useState(false)
  const [preview, setPreview] = useState<DuplicatePreview | null>(null)
  const [creating, setCreating] = useState(false)
  const [error, setError] = useState("")
  const [copies, setCopies] = useState<EntryCopy[] | null>(null)
  // A copy that is ready after the user has left the page must not take them away from where they are.
  const mounted = useRef(false)
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  const amount = Number(count)
  const validAmount = Number.isInteger(amount) && amount >= 1 && amount <= MAX_COPIES
  // Several copies of "Box 3" become "Box 4", "Box 5". The server counts, because it knows which names are taken.
  const countsOn = amount > 1 && /[0-9]$/.test(entry.name)
  const suffixLength = t("articles.page.copyName", { name: "" }).length
  const copyName = t("articles.page.copyName", { name: entry.name.slice(0, NAME_MAX_LENGTH - suffixLength) })
  const name = typedName ?? (countsOn ? entry.name : copyName)

  useEffect(() => {
    if (!validAmount) return
    let current = true
    const timer = window.setTimeout(() => {
      inventoryApi.checkDuplicate(entry.uuid, { name: name.trim(), count: amount, contents, photos: false }).then(
        (result) => { if (current) setPreview(result) },
        (reason: unknown) => { if (current) setError(reason instanceof Error ? reason.message : t("duplicate.error")) },
      )
    }, 200)
    return () => {
      current = false
      window.clearTimeout(timer)
    }
  }, [amount, contents, entry.uuid, name, t, validAmount])

  const tooMany = preview !== null && preview.entries > preview.max_entries

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setCreating(true)
    setError("")
    try {
      const result = await inventoryApi.duplicateEntry(entry.uuid, { name: name.trim(), count: amount, contents, photos })
      window.dispatchEvent(new Event("openinvento:inventory-moved"))
      if (!mounted.current) return
      if (result.copies.length > 1) {
        setCopies(result.copies)
        return
      }
      onClose()
      navigate(`/app/${ENTRY_PATHS[entry.type]}/${result.uuid}`, { state: { duplicatedFrom: entry.uuid } })
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("duplicate.error"))
    } finally {
      setCreating(false)
    }
  }

  if (copies) return <CopiesDialog type={entry.type} created={copies} onClose={onClose} />

  // Without articles in it, both choices are the same.
  const choices: DuplicateContents[] = !preview?.contents.all ? []
    : preview.contents.containers > 0 && preview.contents.containers < preview.contents.all ? ["none", "containers", "all"]
      : ["none", "all"]

  return (
    <InventoryModal
      title={t("duplicate.title", { name: entry.name })}
      open
      submitting={creating || preview === null || tooMany}
      submitLabel={t("articles.page.duplicate")}
      submittingLabel={creating ? t("duplicate.creating") : t("articles.page.duplicate")}
      // Closing it now would hide what is created.
      onClose={() => { if (!creating) onClose() }}
      onSubmit={create}
    >
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <label className="grid gap-1.5 text-sm font-medium">
        {t("duplicate.count")}
        <input
          autoFocus
          type="number"
          name="count"
          inputMode="numeric"
          min={1}
          max={MAX_COPIES}
          required
          value={count}
          onChange={(event) => setCount(event.target.value)}
          className="h-10 w-28 rounded-lg border bg-background px-3 font-normal"
        />
      </label>
      <label className="grid gap-1.5 text-sm font-medium">
        {t("navActions.name")}
        <input
          name="name"
          maxLength={NAME_MAX_LENGTH}
          required
          value={name}
          onChange={(event) => setTypedName(event.target.value)}
          className="h-10 rounded-lg border bg-background px-3 font-normal"
        />
        {amount > 1 && <span className="text-xs font-normal text-muted-foreground">{t("duplicate.countOnHint")}</span>}
      </label>
      {amount > 1 && preview && preview.names.length > 1 && (
        <p data-copy-names className="rounded-lg bg-muted p-3 text-sm break-words">
          {t("duplicate.names", { first: preview.names[0], last: preview.names.at(-1) })}
        </p>
      )}
      {choices.length > 0 && (
        <fieldset className="grid gap-2">
          <legend className="mb-1.5 text-sm font-medium">{t("duplicate.contents")}</legend>
          {choices.map((choice) => (
            <label key={choice} className="flex cursor-pointer gap-3 rounded-lg border p-3 text-sm has-checked:border-primary has-checked:bg-primary/5">
              <input type="radio" name="contents" value={choice} checked={contents === choice} onChange={() => setContents(choice)} />
              {t(choice === "containers" && entry.type === "area" ? "duplicate.containersOfArea" : `duplicate.${choice}`, { amount: choice === "none" ? 0 : preview?.contents[choice] })}
            </label>
          ))}
          <p className="text-xs text-muted-foreground">{t("duplicate.contentsHint")}</p>
        </fieldset>
      )}
      {preview !== null && preview.photos > 0 && (
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" name="photos" className="mt-1" checked={photos} onChange={(event) => setPhotos(event.target.checked)} />
          <span className="min-w-0">
            <span className="block font-medium">{t("duplicate.photos")}</span>
            <span className="block text-xs text-muted-foreground">{t("duplicate.photosHint")}</span>
          </span>
        </label>
      )}
      {tooMany && (
        <p role="alert" className="text-sm text-destructive">
          {t("duplicate.tooMany", { entries: preview.entries, max: preview.max_entries })}
        </p>
      )}
    </InventoryModal>
  )
}

/** What became of several copies, with what is usually done next. */
function CopiesDialog({ type, created, onClose }: { type: Original["type"]; created: EntryCopy[]; onClose: () => void }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const canDelete = useCan("delete")
  const [copies, setCopies] = useState(created)
  const [deleting, setDeleting] = useState(false)
  const [error, setError] = useState("")

  function printLabels(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    navigate("/app/codemanagement", { state: { printCodesOf: copies.map(({ uuid }) => uuid) } satisfies PrintRequest })
  }

  async function deleteCopies() {
    if (!await askConfirm({
      title: t("duplicate.deleteQuestion.title"),
      text: t("duplicate.deleteQuestion.text", { count: copies.length }),
      action: t("duplicate.deleteCopies"),
      destructive: true,
    })) return
    setDeleting(true)
    setError("")
    let left = copies
    try {
      for (const { uuid } of copies) {
        const deleted = await deleteOrConfirm((confirmed) => (
          inventoryApi.remove(ENTRY_PATHS[type], uuid, { delete_contents: true, ...confirmed })
        ))
        if (deleted) left = left.filter((copy) => copy.uuid !== uuid)
      }
      if (left.length) {
        // Still in use, and the user wants to keep them.
        setCopies(left)
        setDeleting(false)
      } else {
        onClose()
      }
    } catch {
      setCopies(left)
      setError(t("duplicate.deleteError"))
      setDeleting(false)
    }
    window.dispatchEvent(new Event("openinvento:inventory-moved"))
  }

  return (
    <InventoryModal
      title={t("duplicate.done", { count: copies.length })}
      open
      submitting={deleting}
      submitLabel={t("duplicate.printLabels")}
      submittingLabel={t("duplicate.printLabels")}
      cancelLabel={t("actions.close")}
      onClose={() => { if (!deleting) onClose() }}
      onSubmit={printLabels}
    >
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <ul className="grid gap-1 text-sm">
        {copies.map(({ uuid, name }) => (
          <li key={uuid}>
            <Link to={`/app/${ENTRY_PATHS[type]}/${uuid}`} onClick={onClose} className="break-words underline underline-offset-4">{name}</Link>
          </li>
        ))}
      </ul>
      {canDelete && (
        <Button type="button" variant="destructive" disabled={deleting} onClick={() => void deleteCopies()}>
          <Trash2 />{t("duplicate.deleteCopies")}
        </Button>
      )}
    </InventoryModal>
  )
}
