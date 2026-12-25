import { useTranslation } from "react-i18next"

import { pieceName } from "@/utils/pieces"

import type { PieceName } from "./api"

type Props = {
  title: string
  // Those of the purchase come first.
  pieces: (PieceName & { gone?: boolean })[]
  // The pieces that were bought with this purchase.
  bought: Set<string>
  // How many go at most.
  count: number
  selected: string[]
  onChange: (selected: string[]) => void
}

/** Asks which recorded pieces leave the stock. Whoever chooses fewer says that the others aren't recorded. */
export default function GoingPieces({ title, pieces, bought, count, selected, onChange }: Props) {
  const { t } = useTranslation()
  const sorted = [...pieces.filter(({ uuid }) => bought.has(uuid)), ...pieces.filter(({ uuid }) => !bought.has(uuid))]

  function toggle(uuid: string) {
    if (selected.includes(uuid)) onChange(selected.filter((other) => other !== uuid))
    // With a single piece, another choice replaces the first one.
    else onChange(count === 1 ? [uuid] : [...selected, uuid])
  }

  return (
    <fieldset className="grid min-w-0 gap-1.5">
      <legend className="mb-1.5 font-medium wrap-anywhere">{title}</legend>
      <ul className="max-h-48 divide-y overflow-y-auto rounded-lg border">
        {sorted.map((piece) => (
          <li key={piece.uuid}>
            <label className="flex cursor-pointer items-start gap-2 p-2 has-disabled:cursor-default has-disabled:opacity-60">
              <input
                type="checkbox" className="mt-0.5 size-4 shrink-0" checked={selected.includes(piece.uuid)}
                disabled={count !== 1 && selected.length >= count && !selected.includes(piece.uuid)} onChange={() => toggle(piece.uuid)}
              />
              <span className="min-w-0 wrap-anywhere">
                {pieceName(piece)}
                <span className="block text-muted-foreground">
                  {[piece.serial_number && piece.note, bought.has(piece.uuid) && t("purchases.pieces.ofThisPurchase"), piece.gone && t("articles.pieces.noLongerInStock")].filter(Boolean).join(" · ")}
                </span>
              </span>
            </label>
          </li>
        ))}
      </ul>
      <p className="text-muted-foreground">{t("purchases.pieces.goingHint", { chosen: selected.length, count })}</p>
    </fieldset>
  )
}
