import type { MorePrintActionProps } from "@/slots/slot-manager"

import BatchPrint from "./BatchPrint"
import SelectionPrint from "./SelectionPrint"
import { usePrinters } from "./use-printers"

/** Printing in the dialog for contents and of a batch in advance, where the options are chosen already. */
export default function PrintAction({ options, batch, ...props }: MorePrintActionProps) {
  const printers = usePrinters(props.inventoryUuid)
  if (!printers || printers.printers.length === 0) return null
  if (batch) return <BatchPrint key={batch.uuid} {...props} batch={batch} options={options} printers={printers} />
  // New for another inventory, so the printer that was used there last is chosen.
  return <SelectionPrint key={props.inventoryUuid} {...props} options={options} printers={printers} />
}
