import { useTranslation } from "react-i18next"
import { SearchIcon } from "lucide-react"

import { Input } from "@/components/ui/input"

type Props = {
  value: string
  // How many offers were found.
  count: number
  onChange: (value: string) => void
}

/** Filters a list of offers, and says how many are left. */
export default function SearchField({ value, count, onChange }: Props) {
  const { t } = useTranslation()
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
      <div className="relative w-full max-w-sm">
        <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
        <Input type="search" className="pl-8" value={value} placeholder={t("sales.search")} aria-label={t("sales.search")} onChange={(event) => onChange(event.target.value)} />
      </div>
      <p className="text-muted-foreground" role="status">{value.trim() && t("sales.found", { count })}</p>
    </div>
  )
}
