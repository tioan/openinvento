import type { MorePrintActionProps } from "@/slots/slot-manager"

import BatchPrint from "./BatchPrint"
import EntryPrintButton from "./EntryPrintButton"
import SelectionPrint from "./SelectionPrint"
import { usePrinters } from "./use-printers"

/** Printing in the dialog for contents, where the options are chosen already, of a batch in advance and on the page of an entry. */
export default function PrintAction({ options, batch, ...props }: MorePrintActionProps) {
  const printers = usePrinters(props.inventoryUuid)
  if (!printers || printers.printers.length === 0) return null
  if (batch) return options && <BatchPrint key={batch.uuid} {...props} batch={batch} options={options} printers={printers} />
  // New for another inventory, so the printer that was used there last is chosen.
  return options
    ? <SelectionPrint key={props.inventoryUuid} {...props} options={options} printers={printers} />
    : <EntryPrintButton key={props.entryUuids.join()} {...props} printers={printers} />
}
