import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"
import { XIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { ApiError } from "@/utils/api/base"

import { collectionsApi, type LoanRequestStatus } from "./api"
import { formatDays } from "./dates"
import { forgetAllRequests, forgetRequest, useRememberedRequests } from "./remembered-requests"

/** The requests a visitor chose to remember in this browser, also those to other collections. */
export default function RememberedRequests() {
  const { t } = useTranslation()
  const tokens = useRememberedRequests()
  if (tokens.length === 0) return null

  return (
    <section className="grid gap-3 rounded-xl border bg-card p-5 text-card-foreground">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div>
          <h2 className="text-lg font-semibold">{t("collections.requests.remembered")}</h2>
          <p className="text-sm text-muted-foreground">{t("collections.requests.rememberedHint")}</p>
        </div>
        {tokens.length > 1 && (
          <Button type="button" variant="outline" size="sm" onClick={() => { if (window.confirm(t("collections.requests.forgetAllConfirm"))) forgetAllRequests() }}>
            {t("collections.requests.forgetAll")}
          </Button>
        )}
      </div>
      <ul className="divide-y">
        {tokens.map((token) => <RememberedRequest key={token} token={token} />)}
      </ul>
    </section>
  )
}

function RememberedRequest({ token }: { token: string }) {
  const { t, i18n } = useTranslation()
  const [request, setRequest] = useState<LoanRequestStatus | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let active = true
    collectionsApi.requestStatus(token).then((loaded) => {
      if (active) setRequest(loaded)
    }).catch((err: unknown) => {
      if (!active) return
      // Withdrawn or deleted: the link will never work again. Any other error may pass.
      if (err instanceof ApiError && err.status === 404) forgetRequest(token)
      else setFailed(true)
    })
    return () => { active = false }
  }, [token])

  const forgetLabel = request ? t("collections.requests.forgetNamed", { name: request.entry_name }) : t("collections.requests.forget")

  return (
    <li className="flex items-center justify-between gap-3 py-3 last:pb-0">
      <div className="min-w-0 text-sm">
        <Link to={`/public/collections/requests/${token}`} className="font-medium break-words text-primary underline underline-offset-4">
          {request ? `${request.entry_name}${request.quantity > 1 ? ` × ${request.quantity}` : ""}` : t("collections.requests.page.title")}
        </Link>
        <p className="text-muted-foreground">
          {request
            ? `${formatDays(i18n.language, request.starts_on, request.ends_on)} · ${t(`collections.requests.state.${request.state}`)}`
            : t(failed ? "collections.requests.page.error" : "collections.loading")}
        </p>
      </div>
      <Button type="button" variant="ghost" size="icon" title={forgetLabel} aria-label={forgetLabel} onClick={() => { if (window.confirm(t("collections.requests.forgetConfirm"))) forgetRequest(token) }}>
        <XIcon />
      </Button>
    </li>
  )
}
