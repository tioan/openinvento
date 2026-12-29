import { useTranslation } from "react-i18next"
import { XIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import type { Article, Box } from "@/utils/api/inventory"

import { quantityName, type ItemLine, type Kit } from "./api"
import LoanItemSelector from "./LoanItemSelector"

type ItemLinesProps = {
  lines: ItemLine[]
  articles: Article[]
  boxes: Box[]
  // Missing where kits can't be chosen.
  kits?: Kit[]
  // The most lines there can be.
  limit?: number
  onChange: (lines: ItemLine[]) => void
}

/** The chosen items and kits with their quantities, and the field to add another one. */
export default function ItemLines({ lines, articles, boxes, kits, limit = Infinity, onChange }: ItemLinesProps) {
  const { t, i18n } = useTranslation()
  const isFree = (entry: { uuid: string }) => !lines.some((line) => line.entry === entry.uuid)
  const isFreeKit = (kit: Kit) => kit.items.length > 0 && !lines.some((line) => line.entry_type === "kit" && line.entry === String(kit.id))
  const contentsOf = (id: string) => kits?.find((kit) => String(kit.id) === id)?.items ?? []

  function add(value: string) {
    const [type, id] = value.split(":")
    const chosen = type === "kit"
      ? kits?.find((kit) => String(kit.id) === id)
      : [...articles, ...boxes].find((candidate) => candidate.uuid === id)
    if (chosen) onChange([...lines, { entry: id, entry_name: chosen.name, entry_type: type as ItemLine["entry_type"], quantity: 1 }])
  }

  return (
    <div className="grid gap-3 text-sm">
      {lines.length > 0 && (
        <ul className="divide-y rounded-lg border">
          {lines.map((line) => (
            <li key={line.entry} className="flex min-h-11 items-center gap-2 py-1 pr-1 pl-3">
              <span className="min-w-0 flex-1 break-words">
                {line.entry_name}
                {line.entry_type === "kit" && <span className="block text-muted-foreground">{new Intl.ListFormat(i18n.language).format(contentsOf(line.entry).map(quantityName))}</span>}
              </span>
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
      {lines.length < limit && (
        // A new selector after every choice, so it is empty for the next item.
        <LoanItemSelector
          key={lines.map((line) => line.entry).join()}
          label={t(kits ? (lines.length > 0 ? "loans.addItem" : "loans.itemOrKit") : lines.length > 0 ? "loans.kits.addItem" : "loans.item")}
          articles={articles.filter(isFree)}
          boxes={boxes.filter(isFree)}
          kits={kits?.filter(isFreeKit)}
          value=""
          onValueChange={add}
        />
      )}
    </div>
  )
}
