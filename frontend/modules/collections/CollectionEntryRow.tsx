import type { MouseEvent, ReactNode } from "react"
import { useTranslation } from "react-i18next"
import { useHref, useLinkClickHandler } from "react-router"
import { ArchiveIcon, BoxIcon } from "lucide-react"

import { SelectionCheckbox } from "@/components/bulk/SelectionCheckbox"
import CardPhoto from "@/components/card-photo"
import { EntityContextMenu } from "@/components/inventory/shared/entity-context-menu"
import { useCardSelection, useSelectionStart } from "@/hooks/use-entry-selection"
import { getSmallPhotoUrl } from "@/utils/api/base"
import { getSelectedInventoryUuid, setSelectedInventory } from "@/utils/api/inventory"

import type { CollectionItem } from "./api"
import RowNote from "./RowNote"

/** With the shift key, the browser would select the text up to here. */
function keepText(event: MouseEvent) {
  if (event.shiftKey) event.preventDefault()
}

/**
 * An entry on the page of a collection. A touch hold starts the selection; while entries are being selected, the whole
 * row selects it instead of opening it, and `children`, the buttons of the row, are hidden. `inventory` is the one of
 * the collection.
 */
export default function CollectionEntryRow({ entry, inventory, children }: { entry: CollectionItem; inventory: string; children: ReactNode }) {
  const { t } = useTranslation()
  const selection = useCardSelection(entry.uuid, entry.type)
  const startSelection = useSelectionStart(entry.uuid, entry.type)
  const path = entry.type === "box" ? `/app/boxes/${entry.uuid}` : `/app/articles/${entry.uuid}`
  const href = useHref(path)
  const follow = useLinkClickHandler<HTMLAnchorElement>(path)

  // Entry pages only load entries of the selected inventory, and the page of a collection also opens for one of
  // another inventory. That inventory is then selected before the entry opens.
  function open(event: MouseEvent<HTMLAnchorElement>) {
    // Of the other buttons, only the middle one opens the entry, in a new tab.
    if (event.button > 1) return
    if (getSelectedInventoryUuid() === inventory) return follow(event)
    setSelectedInventory(inventory)
    // A click that opens a new tab or window loads the page there. The selection counts for this one too, so the areas
    // in its sidebar have to be loaded again.
    if (event.button === 1 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
      window.dispatchEvent(new Event("openinvento:inventory-moved"))
      return
    }
    // The mounted layout only loads the selected inventory on load, like the inventory switcher.
    event.preventDefault()
    window.location.assign(event.currentTarget.href)
  }

  const content = (
    <>
      {entry.image ? (
        <CardPhoto src={getSmallPhotoUrl(entry.image) ?? ""} className="size-10 shrink-0 rounded-md object-cover" />
      ) : (
        <span className="flex size-10 shrink-0 items-center justify-center rounded-md bg-muted/40">
          {entry.type === "box" ? <BoxIcon className="size-4 text-muted-foreground" /> : <ArchiveIcon className="size-4 text-muted-foreground" />}
        </span>
      )}
      <span className="min-w-0">
        <span className="block truncate font-medium">{entry.name}</span>
        <span className="block truncate text-sm text-muted-foreground">{entry.location.length ? entry.location.join(" › ") : t("collections.noLocation")}</span>
        {entry.through_tags.length > 0 && <span className="block truncate text-xs text-muted-foreground">{t("collections.rule.through", { tags: entry.through_tags.join(", ") })}</span>}
        {entry.hidden && <span className="block text-xs text-muted-foreground">{t("collections.public.hidden")}</span>}
      </span>
    </>
  )

  // The row has the same elements with and without the selection: the end of a touch hold goes to what was touched,
  // and the browser only takes it back while that is still in the page.
  return (
    // The border is outside of the menu, which wraps the row in an element of its own.
    <div className="border-b last:border-b-0">
      <EntityContextMenu label={entry.name} onHold={startSelection}>
        <div
          className={`p-3 ${selection ? `cursor-pointer transition-colors ${selection.selected ? "bg-primary/10" : "hover:bg-muted/50"}` : ""}`}
          onMouseDown={selection ? keepText : undefined} onClick={selection ? (event) => selection.toggle(event.shiftKey) : undefined}
        >
          <div className={`flex items-center ${selection ? "gap-3" : "justify-between gap-4"}`}>
            {selection && <SelectionCheckbox selection={selection} name={entry.name} />}
            {/* Without the callout, a touch hold on iOS would show a preview of the link. */}
            <a href={selection ? undefined : href} onClick={selection ? undefined : open} onAuxClick={selection ? undefined : open} className={`flex min-w-0 items-center gap-3 [-webkit-touch-callout:none] ${selection ? "" : "hover:text-primary"}`}>
              {content}
            </a>
            <span className={selection ? "hidden" : "contents"}>{children}</span>
          </div>
          {/* Not in the link: "Show more" is a button. */}
          <RowNote row={entry} className="mt-1.5" />
        </div>
      </EntityContextMenu>
    </div>
  )
}
