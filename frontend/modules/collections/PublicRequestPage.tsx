import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { useParams } from "react-router"

import { Button } from "@/components/ui/button"
import { ApiError } from "@/utils/api/base"

import { collectionErrorMessage, collectionsApi, type LoanRequestStatus } from "./api"
import { formatDays } from "./dates"
import { forgetRequest } from "./remembered-requests"
import RememberRequest from "./RememberRequest"

/** The private link of a visitor who asked to borrow an entry, at /public/collections/requests/<token>. */
export default function PublicRequestPage() {
  const { token = "" } = useParams()
  return <RequestStatusView key={token} token={token} />
}

function RequestStatusView({ token }: { token: string }) {
  const { t, i18n } = useTranslation()
  const [request, setRequest] = useState<LoanRequestStatus | null>(null)
  const [failure, setFailure] = useState<"notFound" | "error" | "withdrawn" | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")

  useEffect(() => {
    let active = true
    collectionsApi.requestStatus(token).then((loaded) => {
      if (active) setRequest(loaded)
    }).catch((err: unknown) => {
      // A failure that is already shown stays: the visitor may have withdrawn the request in the meantime.
      if (active) setFailure((shown) => shown ?? (err instanceof ApiError && err.status === 404 ? "notFound" : "error"))
    })
    return () => { active = false }
  }, [token, attempt])

  async function withdraw() {
    if (!window.confirm(t("collections.requests.withdrawConfirm"))) return
    setBusy(true)
    setError("")
    try {
      await collectionsApi.withdrawRequest(token)
      forgetRequest(token)
      setFailure("withdrawn")
    } catch (err) {
      setError(collectionErrorMessage(err, t, "collections.errors.withdraw"))
      // It may have been decided in the meantime.
      setAttempt((count) => count + 1)
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-xl flex-col gap-6 px-4 py-8 sm:py-12">
      {/* The address is secret: keep it out of search engines and of the referrer sent to other sites. */}
      <meta name="robots" content="noindex" />
      <meta name="referrer" content="no-referrer" />
      {failure ? (
        <div className="m-auto grid justify-items-center gap-3 text-center">
          <h1 className="text-2xl font-bold">{t(`collections.requests.page.${failure}`)}</h1>
          {failure === "error"
            ? <Button type="button" variant="outline" onClick={() => { setFailure(null); setAttempt((count) => count + 1) }}>{t("collections.retry")}</Button>
            : <p className="text-muted-foreground">{t(`collections.requests.page.${failure}Hint`)}</p>}
        </div>
      ) : !request ? (
        <p className="m-auto text-sm text-muted-foreground" role="status">{t("collections.loading")}</p>
      ) : (
        <>
          <header className="grid gap-1">
            <p className="text-sm text-muted-foreground">{t("collections.requests.page.title")}</p>
            <h1 className="text-3xl font-bold break-words">{request.entry_name}{request.quantity > 1 ? ` × ${request.quantity}` : ""}</h1>
            <p className="text-muted-foreground">{formatDays(i18n.language, request.starts_on, request.ends_on)}</p>
          </header>
          <section className="grid gap-3 rounded-xl border bg-card p-5 text-card-foreground">
            <h2 className="text-lg font-semibold">{t(`collections.requests.state.${request.state}`)}</h2>
            <p className="text-sm text-muted-foreground">{t(`collections.requests.page.${request.state}`)}</p>
            {request.answer && (
              <div className="grid gap-1 border-t pt-3">
                <h3 className="text-sm font-medium">{t("collections.requests.answer")}</h3>
                <p className="whitespace-pre-line break-words">{request.answer}</p>
              </div>
            )}
          </section>
          {error && <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{error}</p>}
          {request.state === "open" && (
            <Button type="button" variant="outline" className="justify-self-start self-start" disabled={busy} onClick={() => void withdraw()}>{t("collections.requests.withdraw")}</Button>
          )}
          <RememberRequest token={token} />
          <p className="text-sm text-muted-foreground">{t("collections.requests.privacyRetention", { count: request.retention_days })}</p>
        </>
      )}
    </main>
  )
}
