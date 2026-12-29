import { useTranslation } from "react-i18next"

import { problemText, type PrintJob } from "./api"

/** One sentence about a job. */
export function useJobText() {
  const { t } = useTranslation()
  return (job: PrintJob) => {
    const problem = job.error ? problemText(t, job.error) : ""
    switch (job.state) {
      case "queued":
        return problem ? `${problem} ${t("labelPrinters.states.retrying")}` : t("labelPrinters.states.queued")
      case "sending":
        return t("labelPrinters.states.sending", { sent: job.sent_count, count: job.count })
      case "sent":
        return t("labelPrinters.states.sent", { printer: job.printer.name })
      case "failed":
        return `${problem} ${t("labelPrinters.states.failed")}`.trim()
      case "unclear":
        return `${problem} ${t("labelPrinters.states.unclear")}`.trim()
      case "cancelled":
        return t("labelPrinters.states.cancelled")
    }
  }
}
