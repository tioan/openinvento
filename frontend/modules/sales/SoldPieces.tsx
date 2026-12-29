import { useTranslation } from "react-i18next"

import { pieceName } from "@/utils/pieces"

import type { RecordedPieces } from "./api"
import type { Choice } from "./sold-pieces"

type Props = {
  article: RecordedPieces
  // How many of the article are sold.
  count: number
  // Set where it isn't clear which article it is about.
  showName: boolean
  choice: Choice
  disabled: boolean
  onChange: (choice: Choice) => void
}

/** Asks which recorded pieces of an article were sold. */
export default function SoldPieces({ article, count, showName, choice, disabled, onChange }: Props) {
  const { t } = useTranslation()
  const isFull = choice.pieces.length >= count

  function toggle(piece: string) {
    const isChosen = choice.pieces.includes(piece)
    // With a single piece, another choice replaces the first one.
    if (count === 1) onChange({ pieces: isChosen ? [] : [piece], others: false })
    else onChange({ ...choice, pieces: isChosen ? choice.pieces.filter((each) => each !== piece) : [...choice.pieces, piece] })
  }

  const rows = [
    ...article.pieces.map((piece) => ({
      key: piece.uuid,
      name: pieceName(piece),
      note: piece.serial_number && piece.note,
      checked: choice.pieces.includes(piece.uuid),
      blocked: count > 1 && isFull && !choice.pieces.includes(piece.uuid),
      onChange: () => toggle(piece.uuid),
    })),
    {
      key: "others",
      name: t("sales.whichSold.others", { count }),
      note: "",
      checked: choice.others,
      blocked: count > 1 && isFull && !choice.others,
      onChange: () => onChange({ pieces: count === 1 ? [] : choice.pieces, others: !choice.others }),
    },
  ]

  return (
    <fieldset disabled={disabled} className="grid min-w-0 gap-1.5">
      <legend className="mb-1.5 font-medium wrap-anywhere">
        {showName && `${article.entry_name}: `}{t("sales.whichSold.question", { count })}
      </legend>
      <ul className="max-h-48 divide-y overflow-y-auto rounded-lg border">
        {rows.map((row) => (
          <li key={row.key}>
            <label className="flex cursor-pointer items-start gap-3 p-3 has-disabled:cursor-default has-disabled:opacity-60">
              <input type="checkbox" className="mt-0.5 size-4 shrink-0" checked={row.checked} disabled={row.blocked} onChange={row.onChange} />
              <span className="min-w-0 wrap-anywhere">
                {row.name}
                {row.note && <span className="block text-xs text-muted-foreground">{row.note}</span>}
              </span>
            </label>
          </li>
        ))}
      </ul>
      {count > 1 && <p className="text-muted-foreground">{t("sales.whichSold.chosen", { chosen: choice.pieces.length, count })}</p>}
    </fieldset>
  )
}
