import { Navigate } from "react-router"

import type { ListActionProps } from "@/slots/slot-manager"
import type { CollectRequest } from "@/utils/collected-entries"

/** Takes the selected entries along to the page where more are added by scanning. */
export function ScanMore({ entries }: ListActionProps) {
  const state: CollectRequest = { collect: entries.map(({ uuid, name, type }) => ({ uuid, name, type })) }
  return <Navigate to="/app/selection" state={state} />
}
