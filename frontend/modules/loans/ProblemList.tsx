import { useState } from "react"
import { useTranslation } from "react-i18next"
import { CheckIcon, TriangleAlertIcon } from "lucide-react"

import { Avatar } from "@/components/avatar"
import { Button } from "@/components/ui/button"

import { loansApi, type Problem } from "./api"
import ReturnNoteView from "./ReturnNoteView"

type ProblemListProps = {
  problems: Problem[]
  // Without it the problems can only be read.
  onResolved?: (problem: Problem) => void
  // Left out where the entry is clear anyway.
  showEntry?: boolean
}

/** Problems found on return that are still open. */
export default function ProblemList({ problems, onResolved, showEntry = false }: ProblemListProps) {
  const { t, i18n } = useTranslation()
  const [busyId, setBusyId] = useState<number | null>(null)
  const [failedId, setFailedId] = useState<number | null>(null)
  const format = new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium" })

  async function resolve(problem: Problem) {
    setBusyId(problem.id)
    setFailedId(null)
    try {
      await loansApi.resolveProblem(problem.id)
      onResolved?.(problem)
    } catch {
      setFailedId(problem.id)
    } finally {
      setBusyId(null)
    }
  }

  return (
    <ul className="divide-y rounded-xl border text-sm">
      {problems.map((problem, index) => {
        const who = problem.is_own ? t("loans.problems.byYou") : problem.recorded_by_name
        return (
          <li key={problem.id} className="flex flex-wrap items-center justify-between gap-3 p-3">
            <div className="flex min-w-0 flex-1 basis-52 gap-3">
              <TriangleAlertIcon className="mt-0.5 size-4 shrink-0 text-destructive" aria-hidden />
              <div className="min-w-0 break-words">
                <p className="font-medium">
                  {showEntry && <>{problem.entry_name}{problem.quantity > 1 ? ` × ${problem.quantity}` : ""}: </>}
                  {problem.text}
                </p>
                {problem.note && <p>{problem.note}</p>}
                <p className="text-muted-foreground">
                  {!problem.is_own && who && <><Avatar name={who} image={problem.recorded_by_image} className="size-5 align-middle" /> </>}
                  {[format.format(new Date(problem.recorded_at)), who, problem.blocks_lending && t("loans.problems.blocked", { count: problem.quantity })].filter(Boolean).join(" · ")}
                </p>
                {/* Once for all problems of the same return. */}
                {problems.findIndex((other) => other.loan === problem.loan) === index && <ReturnNoteView name={problem.entry_name} note={problem.return_note} photos={problem.photos} />}
                {failedId === problem.id && <p className="text-destructive" role="alert">{t("loans.errors.resolve")}</p>}
              </div>
            </div>
            {onResolved && (
              <Button type="button" variant="outline" size="sm" disabled={busyId !== null} onClick={() => void resolve(problem)}>
                <CheckIcon />{t("loans.problems.resolve")}
              </Button>
            )}
          </li>
        )
      })}
    </ul>
  )
}
