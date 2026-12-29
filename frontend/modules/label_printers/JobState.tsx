import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import { Button } from "@/components/ui/button"

import type { PrintJob } from "./api"
import { useJobText } from "./job-text"

/** What became of the job that was just started, below the button. */
export default function JobState({ job, error, onCancel, onAgain }: {
  job: PrintJob | null
  error: string
  onCancel: () => void
  onAgain?: () => void
}) {
  const { t } = useTranslation()
  const jobText = useJobText()
  const bad = job?.state === "failed" || job?.state === "unclear"
  return (
    <>
      <div role="status" className="text-sm empty:hidden">
        {job && <p className={bad ? "text-destructive" : "text-muted-foreground"}>{jobText(job)}</p>}
      </div>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {job?.state === "queued" && (
        <Button type="button" variant="outline" size="sm" onClick={onCancel}>{t("labelPrinters.cancel")}</Button>
      )}
      {job?.state === "failed" && onAgain && (
        <Button type="button" variant="outline" size="sm" onClick={onAgain}>{t("labelPrinters.tryAgain")}</Button>
      )}
      {job?.state === "unclear" && job.inventory && (
        <Link to="/app/label-printers" className="text-sm underline underline-offset-2">{t("labelPrinters.chooseMissing")}</Link>
      )}
    </>
  )
}
