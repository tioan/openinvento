import { useTranslation } from "react-i18next"
import { CircleCheckIcon, ClockIcon, ImageIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { getApiUrl } from "@/utils/api/base"

import type { PublicCollectionEntry } from "./api"

type PublicEntryCardProps = {
  entry: PublicCollectionEntry
  // Opens the form to borrow it; missing while visitors can't ask.
  onAsk?: () => void
}

/** One entry on the public page of a collection. */
export default function PublicEntryCard({ entry, onAsk }: PublicEntryCardProps) {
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
      {onAsk && (
        <div className="mt-auto p-3 pt-0">
          <Button type="button" variant="outline" size="sm" className="w-full" aria-label={t("collections.requests.askFor", { name: entry.name })} onClick={onAsk}>
            {t("collections.requests.ask")}
          </Button>
        </div>
      )}
    </li>
  )
}
