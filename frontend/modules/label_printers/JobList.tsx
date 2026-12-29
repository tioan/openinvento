import { useCallback, useEffect, useState } from "react"
import { useTranslation } from "react-i18next"

import { Avatar } from "@/components/avatar"
import { Button } from "@/components/ui/button"

import { labelPrintersApi, requestErrorText, type JobLabel, type PrintJob } from "./api"
import { useJobText } from "./job-text"
import { usePrintJob } from "./use-print-job"

/** The jobs of the last days. Labels of a job can be printed again, all or only those that are missing. */
export default function JobList({ inventory }: { inventory: string }) {
  const { t } = useTranslation()
  const [jobs, setJobs] = useState<PrintJob[] | null>(null)
  const [error, setError] = useState("")
  const [version, setVersion] = useState(0)
  const reload = useCallback(() => setVersion((current) => current + 1), [])
  const moving = jobs?.some(({ state }) => state === "queued" || state === "sending") ?? false

  useEffect(() => {
    let active = true
    labelPrintersApi.jobs(inventory)
      .then((loaded) => { if (active) { setJobs(loaded); setError("") } })
      .catch((reason: unknown) => { if (active) setError(requestErrorText(t, reason)) })
    return () => { active = false }
  }, [inventory, version, t])

  useEffect(() => {
    if (!moving) return
    const timer = window.setInterval(reload, 2000)
    return () => window.clearInterval(timer)
  }, [moving, reload])

  return (
    <section className="grid gap-3" aria-labelledby="print-jobs">
      <h2 id="print-jobs" className="text-lg font-semibold">{t("labelPrinters.jobs")}</h2>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {!jobs && !error && <p className="text-sm text-muted-foreground">{t("labelPrinters.loading")}</p>}
      {jobs?.length === 0 && <p className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("labelPrinters.noJobs")}</p>}
      {jobs && jobs.length > 0 && (
        <ul className="grid gap-3">
          {jobs.map((job) => <JobCard key={job.uuid} job={job} onChanged={reload} />)}
        </ul>
      )}
    </section>
  )
}

function JobCard({ job, onChanged }: { job: PrintJob; onChanged: () => void }) {
  const { t, i18n } = useTranslation()
  const jobText = useJobText()
  const [error, setError] = useState("")
  const [labels, setLabels] = useState<JobLabel[] | null>(null)
  const finished = job.state !== "queued" && job.state !== "sending"
  const bad = job.state === "failed" || job.state === "unclear"

  async function run(action: () => Promise<void>) {
    setError("")
    try {
      await action()
    } catch (reason) {
      setError(requestErrorText(t, reason))
    }
  }

  return (
    <li className="grid gap-2 rounded-xl border bg-card p-4" data-testid="print-job">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <h3 className="min-w-0 font-medium wrap-anywhere">
          {job.count > 1 ? t("labelPrinters.firstAndMore", { name: job.first, count: job.count - 1 }) : job.first}
        </h3>
        <p className="text-sm text-muted-foreground">
          {new Date(job.created_at).toLocaleString(i18n.language, { dateStyle: "medium", timeStyle: "short" })}
        </p>
      </div>
      <p className="text-sm wrap-anywhere text-muted-foreground">
        {job.printer.name}
        {job.created_by && <> · <Avatar name={job.created_by.name} image={job.created_by.image} className="size-5 align-middle" /> {job.created_by.name}</>}
      </p>
      <p className={bad ? "text-sm text-destructive" : "text-sm"}>{jobText(job)}</p>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <div className="flex flex-wrap gap-2 empty:hidden">
        {job.state === "queued" && (
          <Button variant="outline" size="sm" onClick={() => void run(async () => { await labelPrintersApi.cancel(job.uuid); onChanged() })}>
            {t("labelPrinters.cancel")}
          </Button>
        )}
        {finished && !labels && (
          <Button variant="outline" size="sm" onClick={() => void run(async () => setLabels((await labelPrintersApi.job(job.uuid)).labels))}>
            {t("labelPrinters.printAgain")}
          </Button>
        )}
      </div>
      {labels && <PrintAgain job={job} labels={labels} onClose={() => setLabels(null)} onPrinted={() => { setLabels(null); onChanged() }} />}
    </li>
  )
}

/** Which labels to print again. If the printer stopped in the middle, those it didn't get are ticked. */
function PrintAgain({ job, labels, onClose, onPrinted }: { job: PrintJob; labels: JobLabel[]; onClose: () => void; onPrinted: () => void }) {
  const { t } = useTranslation()
  const { error, busy, start } = usePrintJob()
  const [ticked, setTicked] = useState(() => new Set(
    labels.map((_, index) => index).filter((index) => job.state !== "unclear" || index >= job.sent_count),
  ))

  function toggle(index: number) {
    setTicked((current) => {
      const next = new Set(current)
      if (!next.delete(index)) next.add(index)
      return next
    })
  }

  async function print() {
    const chosen = [...ticked].sort((a, b) => a - b)
    const created = await start([job.uuid, chosen], (uuid) => labelPrintersApi.again(uuid, job.uuid, chosen))
    if (created) onPrinted()
  }

  return (
    <fieldset className="grid gap-3 rounded-lg border p-3">
      <legend className="px-1 text-sm font-medium">{t("labelPrinters.whichAgain")}</legend>
      {job.state === "unclear" && <p className="text-sm text-muted-foreground">{t("labelPrinters.unclearHint", { sent: job.sent_count })}</p>}
      <div className="grid max-h-72 gap-2 overflow-y-auto">
        {labels.map((label, index) => (
          <label key={index} className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={ticked.has(index)} onChange={() => toggle(index)} />
            <span className="min-w-0 wrap-anywhere">{index + 1}. <span className="font-mono">{label.identifier}</span> {label.name}</span>
          </label>
        ))}
      </div>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" disabled={busy || ticked.size === 0} onClick={() => void print()}>{t("labelPrinters.printCount", { count: ticked.size })}</Button>
        <Button size="sm" variant="outline" onClick={onClose}>{t("labelPrinters.close")}</Button>
      </div>
    </fieldset>
  )
}
