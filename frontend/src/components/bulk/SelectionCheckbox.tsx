import type { CardSelection } from "@/hooks/use-entry-selection"
import { cn } from "cn"

/** The checkbox of an entry in a list. EntrySelection reads the order of the entries from these. */
export function SelectionCheckbox({ selection, name, className }: { selection: CardSelection; name: string; className?: string }) {
  return (
    <input
      type="checkbox"
      data-entry-checkbox
      value={selection.uuid}
      aria-label={name}
      checked={selection.selected}
      // React's change event of a checkbox comes from its click, which knows the shift key.
      onChange={(event) => selection.toggle((event.nativeEvent as MouseEvent).shiftKey)}
      onClick={(event) => event.stopPropagation()}
      className={cn("size-5 shrink-0 accent-primary", className)}
    />
  )
}
