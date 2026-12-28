import { useTranslation } from "react-i18next"

import { isFree, type DecidableItem, type RequestTexts } from "./decisions"

/** Whether an item of an open request is free. */
export default function FreeHint({ item, texts }: { item: Pick<DecidableItem, "state" | "can_accept" | "free_pieces" | "quantity" | "lendable">; texts: RequestTexts }) {
  const { t } = useTranslation()
  if (item.state === "expired") return <p className="text-muted-foreground">{t(`${texts.prefix}.state.expired`)}</p>
  if (item.state !== "open") return null
  if (isFree(item)) return <p className="text-emerald-700 dark:text-emerald-400">{t(`${texts.prefix}.free`)}</p>
  return (
    <p className="text-amber-700 dark:text-amber-400">
      {item.can_accept
        ? t(`${texts.prefix}.notFree`, { available: item.free_pieces ?? 0 })
        : t(item.lendable === false ? "visitorRequests.notLendable" : texts.notBookable)}
    </p>
  )
}
