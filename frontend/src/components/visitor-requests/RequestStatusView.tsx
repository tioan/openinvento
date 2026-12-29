import { useEffect, useState, type ReactNode } from "react"
import { useTranslation } from "react-i18next"

import { VisitorLanguage } from "@/components/language-select"
import PoweredBy from "@/components/powered-by"
import { askConfirm } from "@/components/confirm/confirm"
import { Button } from "@/components/ui/button"
import { ApiError } from "@/utils/api/base"

import RememberRequest from "./RememberRequest"
import type { RequestStore } from "./request-store"

type BaseRequest = { state: string; answer: string; needs_everything: boolean }

type Described = {
  // What was asked for, like "3 items".
  title: string
  // Below the title, to tell what is asked for apart from others of the same name.
  place?: ReactNode
  subtitle?: string
  state: string
  stateHint: string
  items: { name: string; place?: ReactNode; details: string; state: string }[]
  // How long the request is kept.
  retention: string
}

type RequestStatusViewProps<Request> = {
  token: string
  store: RequestStore
  // Has to be the same function all the time.
  load: (token: string) => Promise<Request>
  withdraw: (token: string) => Promise<unknown>
  withdrawError: (error: unknown) => string
  describe: (request: Request) => Described
}

/** The page behind a visitor's private link: what became of the request, and withdrawing it. */
export default function RequestStatusView<Request extends BaseRequest>({ token, store, load, withdraw, withdrawError, describe }: RequestStatusViewProps<Request>) {
  const { t } = useTranslation()
  const [request, setRequest] = useState<Request | null>(null)
  const [failure, setFailure] = useState<"notFound" | "error" | "withdrawn" | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")

  useEffect(() => {
    let active = true
    load(token).then((loaded) => {
      if (active) setRequest(loaded)
    }).catch((err: unknown) => {
      // A failure that is already shown stays: the visitor may have withdrawn the request in the meantime.
      if (active) setFailure((shown) => shown ?? (err instanceof ApiError && err.status === 404 ? "notFound" : "error"))
    })
    return () => { active = false }
  }, [token, attempt, load])

  async function handleWithdraw() {
    if (!await askConfirm({
      title: t("visitorRequests.withdrawQuestion.title"),
      text: t("visitorRequests.withdrawQuestion.text"),
      action: t("visitorRequests.withdraw"),
      destructive: true,
    })) return
    setBusy(true)
    setError("")
    try {
      await withdraw(token)
      store.forget(token)
      setFailure("withdrawn")
    } catch (err) {
      setError(withdrawError(err))
      // It may have been decided in the meantime.
      setAttempt((count) => count + 1)
    } finally {
      setBusy(false)
    }
  }

  const described = request && describe(request)

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-xl flex-col gap-6 px-4 py-8 sm:py-12">
      {/* The address is secret: keep it out of search engines and of the referrer sent to other sites. */}
      <meta name="robots" content="noindex" />
      <meta name="referrer" content="no-referrer" />
      <VisitorLanguage />
      {failure ? (
        <div className="m-auto grid justify-items-center gap-3 text-center">
          <h1 className="text-2xl font-bold">{t(`visitorRequests.page.${failure}`)}</h1>
          {failure === "error"
            ? <Button type="button" variant="outline" onClick={() => { setFailure(null); setAttempt((count) => count + 1) }}>{t("visitorRequests.retry")}</Button>
            : <p className="text-muted-foreground">{t(`visitorRequests.page.${failure}Hint`)}</p>}
        </div>
      ) : !request || !described ? (
        <p className="m-auto text-sm text-muted-foreground" role="status">{t("visitorRequests.loading")}</p>
      ) : (
        <>
          <header className="grid gap-1">
            <p className="text-sm text-muted-foreground">{t("visitorRequests.page.title")}</p>
            <h1 className="text-3xl font-bold break-words">{described.title}</h1>
            {described.place}
            {described.subtitle && <p className="text-muted-foreground">{described.subtitle}</p>}
          </header>
          <section className="grid gap-3 rounded-xl border bg-card p-5 text-card-foreground">
            <h2 className="text-lg font-semibold">{described.state}</h2>
            <p className="text-sm text-muted-foreground">{described.stateHint}</p>
            {request.answer && (
              <div className="grid gap-1 border-t pt-3">
                <h3 className="text-sm font-medium">{t("visitorRequests.answer")}</h3>
                <p className="whitespace-pre-line break-words">{request.answer}</p>
              </div>
            )}
          </section>
          {described.items.length > 1 && (
            <ul className="divide-y rounded-xl border" aria-label={t("visitorRequests.items")}>
              {described.items.map((item, index) => (
                <li key={index} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 p-4">
                  <div className="min-w-0">
                    <p className="font-medium break-words">{item.name} {item.place}</p>
                    <p className="text-sm text-muted-foreground">{item.details}</p>
                  </div>
                  <p className="text-sm">{item.state}</p>
                </li>
              ))}
            </ul>
          )}
          {request.needs_everything && request.state === "open" && <p className="text-sm text-muted-foreground">{t("visitorRequests.page.needsEverything")}</p>}
          {error && <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{error}</p>}
          {request.state === "open" && (
            <Button type="button" variant="outline" className="justify-self-start self-start" disabled={busy} onClick={() => void handleWithdraw()}>{t("visitorRequests.withdraw")}</Button>
          )}
          <RememberRequest token={token} store={store} />
          <p className="text-sm text-muted-foreground">{described.retention}</p>
        </>
      )}
      <PoweredBy />
    </main>
  )
}
