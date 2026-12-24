import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"

import { useCan } from "@/hooks/use-can"

import { loansApi, onLoansChanged, type Problem } from "./api"
import ProblemList from "./ProblemList"

/** On the entry page: what was wrong when it came back. Only shown if there is something. */
export default function EntryProblemsCard({ entryUuid }: { entryUuid: string }) {
  // The page stays mounted when it changes to another entry. The problems of the old one must not stay.
  return <EntryProblems key={entryUuid} entryUuid={entryUuid} />
}

function EntryProblems({ entryUuid }: { entryUuid: string }) {
  const { t } = useTranslation()
  const canEdit = useCan("edit")
  const [problems, setProblems] = useState<Problem[]>([])
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let active = true
    const load = () => loansApi.listProblems({ entry: entryUuid })
      .then((loaded) => { if (active) { setProblems(loaded); setFailed(false) } })
      .catch(() => { if (active) { setProblems([]); setFailed(true) } })
    void load()
    // It can be returned with the actions on top of the same page.
    const stop = onLoansChanged(entryUuid, () => void load())
    return () => { active = false; stop() }
  }, [entryUuid])

  if (failed) return <p role="alert" className="text-sm text-destructive">{t("loans.errors.problemLoad")}</p>
  if (problems.length === 0) return null

  return (
    <section className="grid gap-3 rounded-xl border bg-muted/15 p-4 sm:p-5" aria-labelledby={`loan-problems-${entryUuid}`}>
      <h2 id={`loan-problems-${entryUuid}`} className="text-sm font-semibold">{t("loans.problems.title")}</h2>
      <ProblemList problems={problems} onResolved={canEdit ? ({ id }) => setProblems((current) => current.filter((problem) => problem.id !== id)) : undefined} />
    </section>
  )
}
