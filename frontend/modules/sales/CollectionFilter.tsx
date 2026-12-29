import { useTranslation } from "react-i18next"
import { XIcon } from "lucide-react"

import { Button } from "@/components/ui/button"

import type { PublicSales } from "./api"
import { selectClass } from "./styles"

type Props = {
  collections: PublicSales["collections"]
  // The id of the one that is shown, or "" for everything.
  value: string
  onChange: (id: string) => void
}

/** Shows only the offers of one public collection. */
export default function CollectionFilter({ collections, value, onChange }: Props) {
  const { t } = useTranslation()
  return (
    <div className="flex flex-wrap items-end gap-2 text-sm">
      <label className="grid w-full max-w-sm gap-1.5">
        <span className="font-medium">{t("sales.public.collection")}</span>
        <select className={selectClass} value={value} onChange={(event) => onChange(event.target.value)}>
          <option value="">{t("sales.public.allCollections")}</option>
          {collections.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
        </select>
      </label>
      {value && <Button type="button" variant="ghost" onClick={() => onChange("")}><XIcon />{t("sales.public.showAll")}</Button>}
    </div>
  )
}
