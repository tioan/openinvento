import { useTranslation } from "react-i18next"

type ItemPlaceProps = {
  identifier?: string | null
  // The places around it, the outermost first.
  path?: string[]
}

/** A line below the name of an item of a request or a reservation: which entry it is and where, to tell identical
 *  ones apart. */
export default function ItemPlace({ identifier, path = [] }: ItemPlaceProps) {
  const { t } = useTranslation()
  if (!identifier && path.length === 0) return null
  return (
    <span className="block text-sm font-normal break-words text-muted-foreground">
      {identifier && (
        <>
          <span className="sr-only">{t("articles.page.fields.identifier")} </span>
          <span className="font-mono">{identifier}</span>
        </>
      )}
      {identifier && path.length > 0 && " · "}
      {path.join(" › ")}
    </span>
  )
}
