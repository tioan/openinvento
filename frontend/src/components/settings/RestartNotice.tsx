import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { RotateCw } from "lucide-react"

import { askConfirm } from "@/components/confirm/confirm"
import { Button } from "@/components/ui/button"
import { ApiError } from "@/utils/api/base"
import { getExternalModules, restartServer } from "@/utils/api/external-modules"

const PAUSE = 2000
const LATE = 180_000

type Props = {
  /** Of the running server, null if it can't restart itself. */
  start: string | null
  disabled: boolean
  reasonText: (reason: unknown) => string
}

/** Shown while modules were installed, updated or removed since the last start. */
export function RestartNotice({ start, disabled, reasonText }: Props) {
  const { t } = useTranslation()
  // The start that is being waited for to end.
  const [ending, setEnding] = useState<string | null>(null)
  const [late, setLate] = useState(false)
  const [error, setError] = useState<unknown>(null)

  useEffect(() => {
    if (ending === null) return
    const timer = window.setInterval(() => {
      // Fails until the server is back.
      void getExternalModules().then((status) => { if (status.start !== ending) window.location.reload() }).catch(() => undefined)
    }, PAUSE)
    const limit = window.setTimeout(() => setLate(true), LATE)
    return () => {
      window.clearInterval(timer)
      window.clearTimeout(limit)
    }
  }, [ending])

  async function restart() {
    if (!await askConfirm({
      title: t("settings.admin.externalModules.restartQuestion.title"),
      text: t("settings.admin.externalModules.restartQuestion.text"),
      action: t("settings.admin.externalModules.restartNow"),
    })) return
    setError(null)
    setEnding(start)
    try {
      await restartServer()
    } catch (reason) {
      // The server can be gone before its answer arrives. Only an answer of the API means that it doesn't restart.
      if (!(reason instanceof ApiError) || !(reason.payload as { code?: string } | null)?.code) return
      setEnding(null)
      setError(reason)
    }
  }

  return (
    <div className="grid gap-3 rounded-xl border p-3 text-sm">
      <p role="status" className="flex items-start gap-2">
        <RotateCw className={`mt-0.5 size-4 shrink-0 ${ending !== null && !late ? "animate-spin" : ""}`} />
        {t(`settings.admin.externalModules.${ending === null ? "nextStart" : late ? "restartLate" : "restarting"}`)}
      </p>
      {start !== null && ending === null && <Button type="button" size="sm" className="justify-self-start" disabled={disabled} onClick={() => void restart()}>
        {t("settings.admin.externalModules.restartNow")}
      </Button>}
      {error !== null && <p role="alert" className="text-destructive">{reasonText(error)}</p>}
    </div>
  )
}
