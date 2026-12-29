import { useTranslation } from "react-i18next"

import { piecesOf } from "./grouping"

/** "· 2 pieces", which moves to the next line as a whole where the name leaves no room. */
function Count({ count, className = "" }: { count: number; className?: string }) {
  const { t } = useTranslation()
  return <>{" "}<span className={`whitespace-nowrap ${className}`}>· {t("collections.public.pieces", { count })}</span></>
}

/** A name with the number of pieces behind it, if it stands for several. */
export function CountedName({ name, entries }: { name: string; entries: { quantity?: number | null }[] }) {
  const count = piecesOf(entries)
  return <>{name}{count > 1 && <Count count={count} />}</>
}

/** What tells the entries of a group apart: the identifier, and how many pieces it is if more than one. */
export function PieceName({ entry }: { entry: { identifier?: string | null; quantity?: number | null } }) {
  const { t } = useTranslation()
  const count = entry.quantity ?? 1
  return (
    <span className="break-all">
      <span className="sr-only">{t("collections.public.identifier")} </span>
      <span className="font-mono font-medium">{entry.identifier}</span>
      {count > 1 && <Count count={count} className="font-normal text-muted-foreground" />}
    </span>
  )
}
