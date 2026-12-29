import { useTranslation } from "react-i18next"
import { CircleCheckIcon, CircleDashedIcon, TriangleAlertIcon } from "lucide-react"

import { CHECKLIST_SETTINGS, type ChecklistKind, type LoanCheck } from "./api"

const ICONS = { open: CircleDashedIcon, done: CircleCheckIcon, problem: TriangleAlertIcon }

/** What was answered on the checklists of a loan, folded in at first. */
export default function LoanChecks({ checks }: { checks: LoanCheck[] }) {
  return (Object.keys(CHECKLIST_SETTINGS) as ChecklistKind[]).map((kind) => (
    <ChecksOfKind key={kind} kind={kind} checks={checks.filter((check) => check.kind === kind)} />
  ))
}

function ChecksOfKind({ kind, checks }: { kind: ChecklistKind; checks: LoanCheck[] }) {
  const { t } = useTranslation()
  if (checks.length === 0) return null

  return (
    <details className="text-sm text-muted-foreground">
      <summary className="cursor-pointer py-1">
        {t(`loans.checklists.results.${kind}`, { done: checks.filter((check) => check.state !== "open").length, count: checks.length })}
      </summary>
      <ul className="grid gap-1 py-1">
        {checks.map((check) => {
          const Icon = ICONS[check.state]
          return (
            <li key={check.id} className="flex gap-2">
              <Icon className="mt-0.5 size-4 shrink-0" aria-hidden />
              <span className="min-w-0 break-words">
                {check.text} – {t(`loans.checklists.states.${kind}.${check.state}`)}{check.resolved_at && ` (${t("loans.problems.resolved")})`}
                {check.note && <span className="block">{check.note}</span>}
              </span>
            </li>
          )
        })}
      </ul>
    </details>
  )
}
