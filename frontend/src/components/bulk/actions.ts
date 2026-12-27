import { Archive, ArrowRightLeft, FileDown, FolderInput, Gauge, ListPlus, QrCode, ScanLine, Shapes, Tags, Trash2 } from "lucide-react"

import type { ListActionRegistration } from "@/slots/slot-manager"
import { CategoryDialog } from "./CategoryDialog"
import { DeleteDialog } from "./DeleteDialog"
import { ExportDialog } from "./ExportDialog"
import { FieldDialog } from "./FieldDialog"
import { InventoryDialog } from "./InventoryDialog"
import { MoveDialog } from "./MoveDialog"
import { PrintLabels } from "./PrintLabels"
import { ScanMore } from "./ScanMore"
import { StatusDialog } from "./StatusDialog"
import { StockDialog } from "./StockDialog"
import { TagsDialog } from "./TagsDialog"

export type BulkAction = Omit<ListActionRegistration, "module"> & {
  /** Has its own button in the bar where there is room. The others are in a menu. */
  primary?: boolean
  destructive?: boolean
  /** Only shown to whoever can edit another inventory too. */
  needsOtherInventory?: boolean
}

/** What OpenInvento itself can do with selected entries, in the order of the bar. Modules register theirs. */
export const bulkActions: BulkAction[] = [
  { id: "move", labelKey: "bulk.move.action", icon: FolderInput, entryTypes: ["area", "shelf", "box", "article"], primary: true, component: MoveDialog },
  { id: "tags", labelKey: "bulk.tags.action", icon: Tags, entryTypes: ["area", "shelf", "box", "article"], primary: true, component: TagsDialog },
  { id: "labels", labelKey: "bulk.labels.action", icon: QrCode, entryTypes: ["area", "shelf", "box", "article"], primary: true, component: PrintLabels },
  { id: "delete", labelKey: "actions.delete", icon: Trash2, entryTypes: ["area", "shelf", "box", "article"], action: "delete", primary: true, destructive: true, component: DeleteDialog },
  { id: "status", labelKey: "entryStatus.change", icon: Archive, entryTypes: ["area", "shelf", "box", "article"], component: StatusDialog },
  { id: "category", labelKey: "bulk.category.title", icon: Shapes, entryTypes: ["area", "shelf", "box", "article"], component: CategoryDialog },
  { id: "field", labelKey: "bulk.field.title", icon: ListPlus, entryTypes: ["area", "shelf", "box", "article"], component: FieldDialog },
  { id: "stock", labelKey: "bulk.stock.title", icon: Gauge, entryTypes: ["article"], component: StockDialog },
  { id: "inventory", labelKey: "bulk.inventory.action", icon: ArrowRightLeft, entryTypes: ["area", "shelf", "box", "article"], action: "delete", needsOtherInventory: true, component: InventoryDialog },
  { id: "export", labelKey: "bulk.export.action", icon: FileDown, entryTypes: ["area", "shelf", "box", "article"], action: "read", component: ExportDialog },
  { id: "scan", labelKey: "collected.scanMore", icon: ScanLine, entryTypes: ["area", "shelf", "box", "article"], action: "read", component: ScanMore },
]
