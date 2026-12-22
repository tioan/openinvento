import { useMemo } from "react"
import { useTranslation } from "react-i18next"

import {
  Combobox,
  ComboboxCollection,
  ComboboxContent,
  ComboboxEmpty,
  ComboboxGroup,
  ComboboxInput,
  ComboboxItem,
  ComboboxLabel,
  ComboboxList,
  ComboboxSeparator,
} from "@/components/ui/combobox"
import type { Article, Box } from "@/utils/api/inventory"

import type { Kit } from "./api"

type ItemKind = "article" | "box" | "kit"
// id: the uuid of an entry or the id of a kit.
type ItemChoice = { kind: ItemKind; id: string; name: string }

type LoanItemSelectorProps = {
  // "Item" if missing.
  label?: string
  articles: Article[]
  boxes: Box[]
  kits?: Kit[]
  // Kind and id, like "box:<uuid>".
  value: string
  onValueChange: (value: string) => void
}

export default function LoanItemSelector({ label, articles, boxes, kits, value, onValueChange }: LoanItemSelectorProps) {
  const { t } = useTranslation()
  const groups = useMemo(() => [
    { label: t("loans.article"), items: articles.map(({ uuid, name }): ItemChoice => ({ kind: "article", id: uuid, name })) },
    { label: t("loans.box"), items: boxes.map(({ uuid, name }): ItemChoice => ({ kind: "box", id: uuid, name })) },
    { label: t("loans.kits.title"), items: (kits ?? []).map(({ id, name }): ItemChoice => ({ kind: "kit", id: String(id), name })) },
  ].filter((group) => group.items.length > 0), [t, articles, boxes, kits])
  const valueOf = (choice: ItemChoice) => `${choice.kind}:${choice.id}`
  const selectedChoice = groups.flatMap((group) => group.items).find((choice) => valueOf(choice) === value)

  return (
    <>
      <label className="grid gap-1.5 text-sm">
        {label ?? t("loans.item")}
        <Combobox<ItemChoice>
          items={groups}
          value={selectedChoice ?? null}
          onValueChange={(choice) => onValueChange(choice ? valueOf(choice) : "")}
          itemToStringValue={valueOf}
          itemToStringLabel={(choice) => choice.name}
          disabled={groups.length === 0}
        >
          <ComboboxInput className="h-9 w-full" placeholder={label ?? t("loans.item")} showClear />
          <ComboboxContent>
            <ComboboxEmpty>{t("loans.noItems")}</ComboboxEmpty>
            <ComboboxList>
              {(group) => <ComboboxGroup key={group.label} items={group.items}>
                <ComboboxLabel>{group.label}</ComboboxLabel>
                <ComboboxCollection>
                  {(choice) => <ComboboxItem key={valueOf(choice)} value={choice}>{choice.name}</ComboboxItem>}
                </ComboboxCollection>
                {group.label !== groups.at(-1)?.label && <ComboboxSeparator />}
              </ComboboxGroup>}
            </ComboboxList>
          </ComboboxContent>
        </Combobox>
      </label>
    </>
  )
}
