import { useTranslation } from "react-i18next"
import { CheckIcon, PackageIcon, RotateCcwIcon } from "lucide-react"

import { Button } from "@/components/ui/button"

import { quantityName, type Loan } from "./api"
import LoanChecks from "./LoanChecks"
import { SelectBox } from "./Selection"
import type { Selection } from "./use-selection"

type KitLoanGroupProps = {
  // All loans of one kit that was lent out.
  loans: Loan[]
  selection: Selection<Loan>
  busy: boolean
  onReturn: (loan: Loan) => void
  onReturnAll: () => void
}

/** A lent kit in the list of loans: what is still missing, and its items to return one by one or all at once. */
export default function KitLoanGroup({ loans, selection, busy, onReturn, onReturnAll }: KitLoanGroupProps) {
  const { t, i18n } = useTranslation()
  const formatDate = (value: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium" }).format(new Date(value))
  const missing = loans.filter((loan) => loan.returned_at === null)
  const { kit_name, due_at, notes } = loans[0]

  return (
    <div className="border-b p-4 last:border-b-0">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex min-w-0 items-center gap-3">
          {selection.enabled && missing.length > 0 ? (
            <SelectBox
              name={kit_name ?? ""}
              checked={missing.every((loan) => selection.selected.includes(loan))}
              disabled={busy}
              onChange={(checked) => selection.toggle(missing.map((loan) => loan.id), checked)}
            />
          ) : <PackageIcon className="size-4 shrink-0 text-muted-foreground" />}
          <div className="min-w-0">
            <p className="font-medium break-words">{kit_name}</p>
            <p className="text-sm text-muted-foreground">{t("loans.due")}: {due_at ? formatDate(due_at) : t("loans.noDueDate")}</p>
            <p className="text-sm break-words text-muted-foreground">
              {missing.length === 0
                ? t("loans.kits.complete", { count: loans.length })
                : t("loans.kits.missing", { items: new Intl.ListFormat(i18n.language).format(missing.map(quantityName)) })}
            </p>
            {notes && <p className="text-sm break-words text-muted-foreground">{t("loans.notesLabel")}: {notes}</p>}
          </div>
        </div>
        {missing.length > 0 && (
          <Button type="button" variant="outline" size="sm" disabled={busy} onClick={onReturnAll}>
            <RotateCcwIcon />{t("loans.kits.returnAll")}
          </Button>
        )}
      </div>
      {missing.length > 0 && (
        <ul className="mt-3 grid gap-2 sm:pl-7">
          {loans.map((loan) => (
            <li key={loan.id} className="flex min-h-7 items-center justify-between gap-3 text-sm">
              <span className="min-w-0 break-words">{quantityName(loan)}</span>
              {loan.returned_at ? (
                <span className="flex shrink-0 items-center gap-1 text-muted-foreground"><CheckIcon className="size-4" />{t("loans.returned", { date: formatDate(loan.returned_at) })}</span>
              ) : (
                <Button type="button" variant="ghost" size="sm" disabled={busy} aria-label={`${t("loans.markReturned")}: ${loan.entry_name}`} onClick={() => onReturn(loan)}>
                  {t("loans.markReturned")}
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {loans.filter((loan) => loan.checks.length > 0).map((loan) => (
        <div key={loan.id} className="mt-2 text-sm sm:pl-7">
          <p className="break-words">{quantityName(loan)}</p>
          <LoanChecks checks={loan.checks} />
        </div>
      ))}
    </div>
  )
}
