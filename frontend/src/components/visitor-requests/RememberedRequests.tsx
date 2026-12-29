import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"
import { XIcon } from "lucide-react"

import { askConfirm } from "@/components/confirm/confirm"
import { Button } from "@/components/ui/button"
import { ApiError } from "@/utils/api/base"

import type { RequestStore } from "./request-store"

type RememberedRequestsProps<Request> = {
  store: RequestStore
  // Of the private links, without the token.
  path: string
  // Has to be the same function all the time.
  load: (token: string) => Promise<Request>
  // What was asked for, and what became of it.
  describe: (request: Request) => { title: string; details: string }
}

/** The requests a visitor chose to remember in this browser, also those made on other pages of the same kind. */
export default function RememberedRequests<Request>({ store, path, load, describe }: RememberedRequestsProps<Request>) {
  const { t } = useTranslation()
  const tokens = store.useTokens()
  if (tokens.length === 0) return null

  async function forgetAll() {
    if (await askConfirm({
      title: t("visitorRequests.forgetAllQuestion.title"),
      text: t("visitorRequests.forgetAllQuestion.text"),
      action: t("visitorRequests.forgetAll"),
      destructive: true,
    })) store.forgetAll()
  }

  return (
    <section className="grid gap-3 rounded-xl border bg-card p-5 text-card-foreground">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div>
          <h2 className="text-lg font-semibold">{t("visitorRequests.remembered")}</h2>
          <p className="text-sm text-muted-foreground">{t("visitorRequests.rememberedHint")}</p>
        </div>
        {tokens.length > 1 && (
          <Button type="button" variant="outline" size="sm" onClick={() => void forgetAll()}>
            {t("visitorRequests.forgetAll")}
          </Button>
        )}
      </div>
      <ul className="divide-y">
        {tokens.map((token) => <RememberedRequest key={token} token={token} store={store} path={path} load={load} describe={describe} />)}
      </ul>
    </section>
  )
}

function RememberedRequest<Request>({ token, store, path, load, describe }: RememberedRequestsProps<Request> & { token: string }) {
  const { t } = useTranslation()
  const [request, setRequest] = useState<Request | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let active = true
    load(token).then((loaded) => {
      if (active) setRequest(loaded)
    }).catch((err: unknown) => {
      if (!active) return
      // Withdrawn or deleted: the link will never work again. Any other error may pass.
      if (err instanceof ApiError && err.status === 404) store.forget(token)
      else setFailed(true)
    })
    return () => { active = false }
  }, [token, load, store])

  const described = request === null ? null : describe(request)
  const forgetLabel = described ? t("visitorRequests.forgetNamed", { name: described.title }) : t("visitorRequests.forget")

  async function forget() {
    if (await askConfirm({
      title: t("visitorRequests.forgetQuestion.title"),
      text: described ? t("visitorRequests.forgetQuestion.textNamed", { name: described.title }) : t("visitorRequests.forgetQuestion.text"),
      action: t("visitorRequests.forgetQuestion.action"),
      destructive: true,
    })) store.forget(token)
  }

  return (
    <li className="flex items-center justify-between gap-3 py-3 last:pb-0">
      <div className="min-w-0 text-sm">
        <Link to={`${path}/${token}`} className="font-medium break-words text-primary underline underline-offset-4">
          {described?.title ?? t("visitorRequests.page.title")}
        </Link>
        <p className="text-muted-foreground">{described?.details ?? t(failed ? "visitorRequests.page.error" : "visitorRequests.loading")}</p>
      </div>
      <Button type="button" variant="ghost" size="icon" title={forgetLabel} aria-label={forgetLabel} onClick={() => void forget()}>
        <XIcon />
      </Button>
    </li>
  )
}
