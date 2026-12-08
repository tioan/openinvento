import { useEffect, useState } from "react"
import { Link, useNavigate, useParams } from "react-router"
import { LoaderCircle } from "lucide-react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import ReservedCodeDialog from "@/components/inventory/ReservedCodeDialog"
import { inventoryApi, type CodeLookupMatch } from "@/utils/api/inventory"
import { openInventoryOfEntry } from "@/utils/scan-code"

/**
 * Target of the URL in a QR code, /i/:code with a label code or /i/:inventory/:identifier, opened by any camera app.
 * Forwards to the page of the entry. It is replaced in the history, so going back does not land
 * here and forward again. Rendered outside AppLayout, which loads the newly selected inventory
 * when it mounts after the redirect.
 */
export default function ScanCode() {
  const { code, inventory, identifier } = useParams()
  const navigate = useNavigate()
  const { t } = useTranslation()
  const [notFound, setNotFound] = useState(false)
  // A code from a preprinted sheet that no entry holds yet: the member can attach it to an entry.
  const [reserved, setReserved] = useState<{ code: string; inventory: { uuid: string; name: string } } | null>(null)

  useEffect(() => {
    let active = true
    void (async () => {
      try {
        // A scan URL names one entry, so there is exactly one match.
        const { matches, reserved: isReserved, code: reservedCode, inventory: reservedInventory } = code !== undefined
          ? await inventoryApi.lookupLabelCode(code)
          : await inventoryApi.lookupCodeInInventory(identifier ?? "", inventory ?? "")
        if (!active) return
        if (isReserved && reservedCode && reservedInventory) {
          setReserved({ code: reservedCode, inventory: reservedInventory })
          return
        }
        const target = matches[0] ? await openInventoryOfEntry(matches[0]) : null
        if (!active) return
        if (target) navigate(target.path, { replace: true })
        else setNotFound(true)
      } catch {
        if (active) setNotFound(true)
      }
    })()
    return () => {
      active = false
    }
  }, [code, inventory, identifier, navigate])

  async function openAssigned(match: CodeLookupMatch) {
    const target = await openInventoryOfEntry(match)
    if (!target) throw new Error(t("scanCode.notFoundDescription"))
    // The layout loads the selected inventory when it mounts, so a full load picks up a changed inventory.
    if (target.inventoryChanged) window.location.assign(target.path)
    else navigate(target.path, { replace: true })
  }
  if (reserved) {
    return <ReservedCodeDialog reserved={reserved} onClose={() => navigate("/app/dashboard", { replace: true })} onAssigned={openAssigned} />
  }
  if (!notFound) {
    return (
      <div className="flex min-h-screen items-center justify-center" role="status" aria-label={t("scanCode.loading")}>
        <LoaderCircle className="size-6 animate-spin" />
      </div>
    )
  }

  // One message for every case, so the page does not reveal whether a code exists in a foreign inventory.
  return (
    <div className="mx-auto flex min-h-screen w-full max-w-md flex-col items-center justify-center gap-4 px-6 text-center">
      <h1 className="text-2xl font-bold">{t("scanCode.notFoundTitle")}</h1>
      <p className="text-muted-foreground">{t("scanCode.notFoundDescription")}</p>
      <Button render={<Link to="/app/dashboard" />} nativeButton={false}>
        {t("scanCode.backToDashboard")}
      </Button>
    </div>
  )
}
