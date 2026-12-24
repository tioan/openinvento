import type { PrintActionProps } from "@/slots/slot-manager"

import EntryPrintButton from "./EntryPrintButton"
import SelectionPrint from "./SelectionPrint"
import { usePrinters } from "./use-printers"

/** Printing on the codes page, where the options are chosen already, and on the page of an entry. */
export default function PrintAction({ options, ...props }: PrintActionProps) {
  const printers = usePrinters(props.inventoryUuid)
  if (!printers || printers.printers.length === 0) return null
  // New for another inventory, so the printer that was used there last is chosen.
  return options
    ? <SelectionPrint key={props.inventoryUuid} {...props} options={options} printers={printers} />
    : <EntryPrintButton key={props.entryUuids.join()} {...props} printers={printers} />
}
