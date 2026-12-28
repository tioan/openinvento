import { useCallback, useEffect, useState } from "react"
import { useTranslation } from "react-i18next"

import { Switch } from "@/components/ui/switch"
import type { SlotProps } from "@/slots/slot-manager"

import { announceLoans, loansApi, onLoansChanged, type EntryLoans } from "./api"

/**
 * On the page of an article or box: whether it can be lent out, reserved and asked for. Who may edit changes it here;
 * the others only see it while it is off.
 */
export default function LendableCard({ entryUuid, entryType }: SlotProps["entry-details"]) {
  if (entryType !== "article" && entryType !== "box") return null
  // The page stays mounted when it changes to another entry.
  return <Lendable key={entryUuid} entryUuid={entryUuid} />
}

type State = Pick<EntryLoans, "lendable" | "can_change_lendable">

function Lendable({ entryUuid }: { entryUuid: string }) {
  const { t } = useTranslation()
  const [state, setState] = useState<State | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<"load" | "change" | null>(null)

  const load = useCallback(() => loansApi.ofEntry(entryUuid)
    .then((loaded) => { setState(loaded); setError(null) })
    .catch(() => setError("load")), [entryUuid])

  useEffect(() => {
    void load()
    return onLoansChanged(entryUuid, () => void load())
  }, [entryUuid, load])

  async function change(lendable: boolean) {
    setBusy(true)
    setError(null)
    try {
      await loansApi.setLendable(entryUuid, lendable)
      setState((current) => current && { ...current, lendable })
      // The buttons to lend it out are on the same page.
      announceLoans(entryUuid)
    } catch {
      setError("change")
    } finally {
      setBusy(false)
    }
  }

  const message = error && <p role="alert" className="text-destructive">{t(`loans.lendable.${error}Error`)}</p>
  if (!state || (state.lendable && !state.can_change_lendable)) return error === "load" ? message : null

  return (
    <section className="grid gap-2 rounded-xl border bg-muted/15 p-4 text-sm sm:p-5" aria-labelledby={`lendable-${entryUuid}`}>
      <div className="flex items-center justify-between gap-3">
        <h2 id={`lendable-${entryUuid}`} className="font-semibold">
          {state.can_change_lendable
            ? <label htmlFor={`lendable-switch-${entryUuid}`}>{t("loans.lendable.label")}</label>
            : t("loans.lendable.notLendable")}
        </h2>
        {state.can_change_lendable && (
          <Switch id={`lendable-switch-${entryUuid}`} checked={state.lendable} disabled={busy} onCheckedChange={(checked) => void change(checked)} />
        )}
      </div>
      <p className="text-muted-foreground">{t(state.lendable ? "loans.lendable.on" : "loans.lendable.off")}</p>
      {message}
    </section>
  )
}
