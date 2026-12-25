import { Navigate } from "react-router"

import type { ListActionProps } from "@/slots/slot-manager"
import type { PrintRequest } from "@/utils/scan-actions"

/** Opens the page for codes with these entries. It knows sheets, tape and the printers. */
export function PrintLabels({ entries }: ListActionProps) {
  const state: PrintRequest = { printCodesOf: entries.map(({ uuid }) => uuid) }
  return <Navigate to="/app/codemanagement" state={state} />
}
