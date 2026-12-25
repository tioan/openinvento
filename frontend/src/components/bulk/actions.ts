import type { ComponentType } from "react"
import { FolderInput, Tags } from "lucide-react"

import type { ListActionEntry, ListActionRegistration } from "@/slots/slot-manager"
import type { BulkResult } from "@/utils/api/bulk"
import { MoveDialog } from "./MoveDialog"
import { TagsDialog } from "./TagsDialog"

export type BulkActionProps = {
  entries: ListActionEntry[]
  /** Like the actions of modules: true also ends the selection. With a result, the bar says what changed. */
  onClose: (done: boolean, result?: BulkResult) => void
  /** Takes entries out of the selection, for those the server refuses. */
  onDeselect: (uuids: string[]) => void
}

export type BulkAction = Omit<ListActionRegistration, "module" | "component"> & {
  /** Has its own button in the bar where there is room. The others are in a menu. */
  primary?: boolean
  component: ComponentType<BulkActionProps>
}

/** What OpenInvento itself can do with selected entries, in the order of the bar. Modules register theirs. */
export const bulkActions: BulkAction[] = [
  { id: "move", labelKey: "bulk.move.action", icon: FolderInput, entryTypes: ["shelf", "box", "article"], primary: true, component: MoveDialog },
  { id: "tags", labelKey: "bulk.tags.action", icon: Tags, entryTypes: ["area", "shelf", "box", "article"], primary: true, component: TagsDialog },
]
