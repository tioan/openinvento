import { useTranslation } from "react-i18next"
import { XIcon } from "lucide-react"

import { NoteText } from "@/components/notes"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import type { Article, Box } from "@/utils/api/inventory"

import { quantityName, type ItemLine, type Kit, type LendingNotes } from "./api"
import LoanItemSelector from "./LoanItemSelector"

type ItemLinesProps = {
  lines: ItemLine[]
  articles: Article[]
  boxes: Box[]
  // Missing where kits can't be chosen.
  kits?: Kit[]
  // What to know about borrowing an entry, by its uuid. Missing where nothing is lent out.
  notes?: Map<string, LendingNotes>
  // The most lines there can be.
  limit?: number
  onChange: (lines: ItemLine[]) => void
}

/** The chosen items and kits with their quantities, and the field to add another one. */
export default function ItemLines({ lines, articles, boxes, kits, notes, limit = Infinity, onChange }: ItemLinesProps) {
  const { t, i18n } = useTranslation()
  const isFree = (entry: { uuid: string }) => !lines.some((line) => line.entry === entry.uuid)
  const isFreeKit = (kit: Kit) => kit.items.length > 0 && !lines.some((line) => line.entry_type === "kit" && line.entry === String(kit.id))
  const kitOf = (id: string) => kits?.find((kit) => String(kit.id) === id)
  const notesOf = (line: ItemLine) => notes && (line.entry_type === "kit" ? kitOf(line.entry) : notes.get(line.entry))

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
            <li key={line.entry} className="py-1 pr-1 pl-3">
              <div className="flex min-h-11 items-center gap-2">
                <div className="min-w-0 flex-1 break-words">
                  {line.entry_name}
                  {line.entry_type === "kit" && <span className="block text-muted-foreground">{new Intl.ListFormat(i18n.language).format((kitOf(line.entry)?.items ?? []).map(quantityName))}</span>}
                </div>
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
              </div>
              {/* Under the row, over its whole width: next to the quantity they would wrap in a narrow column on a phone. */}
              <NoteText kind="visitors" clamp className="pr-2 pb-1.5 text-muted-foreground" text={notesOf(line)?.public_note ?? ""} />
              <NoteText kind="internal" clamp className="pr-2 pb-1.5 text-muted-foreground" text={notesOf(line)?.internal_note ?? ""} />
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
