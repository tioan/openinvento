import { useState } from "react"
import { useTranslation } from "react-i18next"

import CopyLink from "@/components/public-link/CopyLink"

import { publicSalesUrl, type SalesSettings } from "./api"
import { selectClass } from "./styles"

/** For members: a link to the public page that shows only the offers of one collection. */
export default function CollectionLink({ token, collections }: { token: string; collections: SalesSettings["collections"] }) {
  const { t } = useTranslation()
  const [selected, setSelected] = useState("")
  const collection = collections.find(({ id }) => id === selected)
  return (
    <div className="grid gap-2">
      <label className="grid gap-1.5">
        <span className="font-medium">{t("sales.public.collectionLink")}</span>
        <span className="text-muted-foreground">{t("sales.public.collectionLinkHint")}</span>
        <select className={`${selectClass} max-w-sm`} value={collection?.id ?? ""} onChange={(event) => setSelected(event.target.value)}>
          <option value="">{t("sales.public.pickCollection")}</option>
          {collections.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
        </select>
      </label>
      {collection && <CopyLink link={publicSalesUrl(token, collection.id)} label={t("sales.public.collectionLinkTo", { name: collection.name })} />}
    </div>
  )
}
