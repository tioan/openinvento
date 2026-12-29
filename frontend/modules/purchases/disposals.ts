import type { TFunction } from "i18next"

import type { Disposal, DisposalReason } from "./api"
import { formatSums } from "./value"

export const disposalReasons: DisposalReason[] = ["given_away", "broken", "lost", "stolen"]

/** What the pieces were worth, in short sentences. */
export function disposalValue({ purchase, notes, replacement }: Disposal, t: TFunction, language: string) {
  const sums = formatSums(purchase, language)
  const texts = [purchase.length === 0 ? t("purchases.disposals.valueUnknown") : t("purchases.disposals.value", { amount: notes.includes("at_least") ? t("purchases.value.atLeast", { amount: sums }) : sums })]
  if (notes.includes("estimated")) texts.push(t("purchases.disposals.estimated"))
  if (notes.includes("without_shares")) texts.push(t("purchases.disposals.withoutShares"))
  if (replacement) texts.push(t("purchases.value.replacementShort", { amount: formatSums([replacement], language) }))
  return texts
}
