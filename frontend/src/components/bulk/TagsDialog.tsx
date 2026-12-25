import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { Minus, Plus } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { bulkApi } from "@/utils/api/bulk"
import { inventoryApi, type Tag } from "@/utils/api/inventory"
import type { BulkActionProps } from "./actions"
import { BulkDialog } from "./BulkDialog"

// Below that, all tags are in view and a search is only in the way.
const MIN_TAGS_FOR_SEARCH = 8

/** Adds tags to the selected entries and removes others. Tags without a choice stay as they are. */
export function TagsDialog({ entries, onClose, onDeselect }: BulkActionProps) {
  const { t } = useTranslation()
  const [tags, setTags] = useState<Tag[] | null>(null)
  const [choices, setChoices] = useState<Record<string, "add" | "remove" | undefined>>({})
  const [query, setQuery] = useState("")
  const [loadError, setLoadError] = useState("")

  useEffect(() => {
    let active = true
    inventoryApi.listTags().then(
      (loaded) => { if (active) setTags(loaded) },
      (reason: unknown) => { if (active) setLoadError(reason instanceof Error ? reason.message : t("bulk.failed")) },
    )
    return () => { active = false }
  }, [t])

  const chosen = (choice: "add" | "remove") => Object.keys(choices).filter((uuid) => choices[uuid] === choice)
  const choose = (uuid: string, choice: "add" | "remove") =>
    setChoices((current) => ({ ...current, [uuid]: current[uuid] === choice ? undefined : choice }))
  const shown = tags?.filter(({ name }) => name.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase())) ?? []

  return (
    <BulkDialog
      title={t("bulk.tags.title")}
      description={t("bulk.tags.description", { count: entries.length })}
      submitLabel={t("bulk.tags.submit")}
      loadError={loadError}
      disabled={chosen("add").length + chosen("remove").length === 0}
      submit={() => bulkApi.changeTags(entries, chosen("add"), chosen("remove"))}
      onClose={onClose}
      onDeselect={onDeselect}
    >
      {tags === null && !loadError && <p className="text-sm text-muted-foreground">{t("bulk.loading")}</p>}
      {tags?.length === 0 && <p className="text-sm text-muted-foreground">{t("bulk.tags.none")}</p>}
      {tags && tags.length >= MIN_TAGS_FOR_SEARCH && (
        <Input value={query} onChange={(event) => setQuery(event.target.value)} aria-label={t("inventoryTags.searchPlaceholder")} placeholder={t("inventoryTags.searchPlaceholder")} />
      )}
      {shown.length > 0 && <ul className="grid max-h-72 gap-1 overflow-y-auto">
        {shown.map(({ uuid, name, color }) => (
          <li key={uuid} className="flex items-center gap-2 text-sm">
            <span className="size-3 shrink-0 rounded-full" style={{ backgroundColor: color }} />
            <span className={`min-w-0 flex-1 wrap-anywhere ${choices[uuid] === "remove" ? "line-through" : choices[uuid] === "add" ? "font-medium" : ""}`}>{name}</span>
            {([["add", Plus], ["remove", Minus]] as const).map(([choice, Icon]) => {
              const label = t(`bulk.tags.${choice}`, { name })
              return (
                <Button key={choice} type="button" size="icon-sm" variant={choices[uuid] === choice ? "default" : "outline"} aria-pressed={choices[uuid] === choice} aria-label={label} title={label} onClick={() => choose(uuid, choice)}>
                  <Icon />
                </Button>
              )
            })}
          </li>
        ))}
      </ul>}
      {tags && tags.length > 0 && shown.length === 0 && <p className="text-sm text-muted-foreground">{t("inventoryTags.noResults")}</p>}
    </BulkDialog>
  )
}
