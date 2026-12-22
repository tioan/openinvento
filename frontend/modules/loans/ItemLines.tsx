import { useTranslation } from "react-i18next"
import { XIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import type { Article, Box } from "@/utils/api/inventory"

import type { ItemLine } from "./api"
import LoanItemSelector from "./LoanItemSelector"

// The limit of the backend, see serializers.py.
const MAX_LINES = 20

type ItemLinesProps = {
  lines: ItemLine[]
  articles: Article[]
  boxes: Box[]
  onChange: (lines: ItemLine[]) => void
}

/** The chosen items with their quantities, and the field to add another one. */
export default function ItemLines({ lines, articles, boxes, onChange }: ItemLinesProps) {
  const { t } = useTranslation()
  const isFree = (entry: { uuid: string }) => !lines.some((line) => line.entry === entry.uuid)

  function add(value: string) {
    const [type, uuid] = value.split(":")
    const entry = [...articles, ...boxes].find((candidate) => candidate.uuid === uuid)
    if (entry) onChange([...lines, { entry: uuid, entry_name: entry.name, entry_type: type as ItemLine["entry_type"], quantity: 1 }])
  }

  return (
    <div className="grid gap-3 text-sm">
      {lines.length > 0 && (
        <ul className="divide-y rounded-lg border">
          {lines.map((line) => (
            <li key={line.entry} className="flex min-h-11 items-center gap-2 py-1 pr-1 pl-3">
              <span className="min-w-0 flex-1 break-words">{line.entry_name}</span>
              {line.entry_type === "article" && (
                <Input
                  type="number"
                  min={1}
                  required
                  className="w-20 shrink-0"
                  aria-label={t("loans.lines.quantityOf", { name: line.entry_name })}
                  value={line.quantity}
                  onChange={(event) => {
                    const quantity = Math.max(1, Number(event.target.value))
                    onChange(lines.map((other) => other.entry === line.entry ? { ...other, quantity } : other))
                  }}
                />
              )}
              <Button type="button" variant="ghost" size="icon" className="shrink-0" aria-label={t("loans.lines.remove", { name: line.entry_name })} onClick={() => onChange(lines.filter((other) => other.entry !== line.entry))}>
                <XIcon />
              </Button>
            </li>
          ))}
        </ul>
      )}
      {lines.length < MAX_LINES && (
        // A new selector after every choice, so it is empty for the next item.
        <LoanItemSelector
          key={lines.map((line) => line.entry).join()}
          label={t(lines.length > 0 ? "loans.addItem" : "loans.item")}
          articles={articles.filter(isFree)}
          boxes={boxes.filter(isFree)}
          value=""
          onValueChange={add}
        />
      )}
    </div>
  )
}
