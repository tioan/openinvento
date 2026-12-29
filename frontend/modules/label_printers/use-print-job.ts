import { useCallback, useEffect, useRef, useState } from "react"
import { useTranslation } from "react-i18next"

import { isUnanswered } from "@/utils/scan-actions"

import { labelPrintersApi, newUuid, requestErrorText, type PrintJob } from "./api"

const isMoving = (job: PrintJob) => job.state === "queued" || job.state === "sending"
// After the last label, the printer can still report the end of its tape.
const WATCH_SENT_MS = 60_000

/**
 * One print job and its state, which is loaded again until nothing can change any more.
 *
 * start() gets the request and what it is about. If no answer comes back, nobody knows whether the job was created. So the
 * same request again uses the same uuid, for which the server creates only one job. With created, it follows a job that
 * exists already.
 */
export function usePrintJob(created: PrintJob | null = null) {
  const { t } = useTranslation()
  const [job, setJob] = useState(created)
  const [error, setError] = useState("")
  const [starting, setStarting] = useState(false)
  const unanswered = useRef<{ about: string; uuid: string } | null>(null)
  const busy = useRef(false)

  const start = useCallback(async (about: unknown, request: (uuid: string) => Promise<PrintJob>) => {
    // Two quick taps are one.
    if (busy.current) return null
    busy.current = true
    setStarting(true)
    setError("")
    setJob(null)
    const key = JSON.stringify(about)
    const uuid = unanswered.current?.about === key ? unanswered.current.uuid : newUuid()
    unanswered.current = { about: key, uuid }
    try {
      const started = await request(uuid)
      unanswered.current = null
      setJob(started)
      return started
    } catch (reason) {
      if (!isUnanswered(reason)) unanswered.current = null
      setError(requestErrorText(t, reason))
      return null
    } finally {
      busy.current = false
      setStarting(false)
    }
  }, [t])

  const uuid = job?.uuid
  const moving = job !== null && isMoving(job)
  const watching = moving || job?.state === "sent"
  useEffect(() => {
    if (!uuid || !watching) return
    let active = true
    let timer = 0
    const until = Date.now() + WATCH_SENT_MS
    const pause = moving ? 1000 : 3000
    const load = () => {
      labelPrintersApi.job(uuid)
        .then((loaded) => { if (active) setJob(loaded) })
        // A phone that was locked goes on when it is back.
        .catch(() => undefined)
        .finally(() => { if (active && (moving || Date.now() < until)) timer = window.setTimeout(load, pause) })
    }
    timer = window.setTimeout(load, pause)
    return () => { active = false; window.clearTimeout(timer) }
  }, [uuid, moving, watching])

  async function cancel() {
    if (!job) return
    setError("")
    try {
      setJob(await labelPrintersApi.cancel(job.uuid))
    } catch (reason) {
      setError(requestErrorText(t, reason))
    }
  }

  return { job, error, busy: starting || moving, start, cancel }
}
