import { useTranslation } from "react-i18next"
import { CheckIcon, CircleCheckIcon, ClockIcon, ImageIcon, PlusIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { getApiUrl } from "@/utils/api/base"

import type { PublicCollectionEntry } from "./api"

type PublicEntryCardProps = {
  entry: PublicCollectionEntry
  // Missing while visitors can't ask to borrow entries.
  requesting?: {
    // Whether the visitor already chose something and picks more.
    collecting: boolean
    chosen: boolean
    // Nothing more can be added.
    full: boolean
    onChange: (chosen: boolean) => void
  }
}

/** One entry on the public page of a collection. */
export default function PublicEntryCard({ entry, requesting }: PublicEntryCardProps) {
  const { t } = useTranslation()
  return (
    <li className="flex flex-col overflow-hidden rounded-xl border bg-card text-card-foreground">
      {entry.image ? (
        <img src={getApiUrl(entry.image)} alt="" loading="lazy" className="aspect-square w-full object-cover" />
      ) : (
        <div className="flex aspect-square w-full items-center justify-center bg-muted/40"><ImageIcon className="size-8 text-muted-foreground" /></div>
      )}
      <div className="grid gap-1 p-3">
        <p className="font-medium break-words">{entry.name}</p>
        {entry.availability === "available" && (
          <p className="flex items-center gap-1.5 text-sm text-emerald-700 dark:text-emerald-400"><CircleCheckIcon className="size-4 shrink-0" />{t("collections.public.available")}</p>
        )}
        {entry.availability === "lent_out" && (
          <p className="flex items-center gap-1.5 text-sm text-muted-foreground"><ClockIcon className="size-4 shrink-0" />{t("collections.public.lentOut")}</p>
        )}
      </div>
      {requesting && (
        <div className="mt-auto p-3 pt-0">
          {requesting.collecting ? (
            <Button
              type="button"
              variant={requesting.chosen ? "default" : "outline"}
              size="sm"
              className="h-auto min-h-8 w-full py-1 whitespace-normal"
              aria-pressed={requesting.chosen}
              aria-label={t("collections.requests.addNamed", { name: entry.name })}
              disabled={requesting.full && !requesting.chosen}
              onClick={() => requesting.onChange(!requesting.chosen)}
            >
              {requesting.chosen ? <CheckIcon /> : <PlusIcon />}{t(requesting.chosen ? "collections.requests.added" : "collections.requests.add")}
            </Button>
          ) : (
            <Button type="button" variant="outline" size="sm" className="h-auto min-h-8 w-full py-1 whitespace-normal" aria-label={t("collections.requests.askFor", { name: entry.name })} onClick={() => requesting.onChange(true)}>
              {t("collections.requests.ask")}
            </Button>
          )}
        </div>
      )}
    </li>
  )
}
