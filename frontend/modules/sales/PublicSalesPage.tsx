import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { useParams } from "react-router"

import { Button } from "@/components/ui/button"
import { ApiError } from "@/utils/api/base"

import { salesApi, type PublicSales } from "./api"
import PublicOfferCard from "./PublicOfferCard"

/** What is for sale in an inventory at /public/sales/<token>, the same for everyone, signed in or not. */
export default function PublicSalesPage() {
  const { token = "" } = useParams()
  // A new page per link, so one inventory's offers never show under another's link.
  return <PublicSalesView key={token} token={token} />
}

function PublicSalesView({ token }: { token: string }) {
  const { t } = useTranslation()
  const [sales, setSales] = useState<PublicSales | null>(null)
  const [failure, setFailure] = useState<"notFound" | "error" | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let active = true
    salesApi.publicPage(token).then((loaded) => {
      if (active) setSales(loaded)
    }).catch((err: unknown) => {
      if (active) setFailure(err instanceof ApiError && err.status === 404 ? "notFound" : "error")
    })
    return () => { active = false }
  }, [token, attempt])

  const title = t("sales.public.pageTitle")
  useEffect(() => {
    const previous = document.title
    document.title = title
    return () => { document.title = previous }
  }, [title])

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-5xl flex-col gap-8 px-4 py-8 sm:px-6 sm:py-12">
      {/* Whoever has the link can open the page, but search engines shouldn't list it. */}
      <meta name="robots" content="noindex" />
      {failure ? (
        <div className="m-auto grid max-w-md justify-items-center gap-3 text-center">
          <h1 className="text-2xl font-bold">{t(failure === "notFound" ? "sales.public.notFound" : "sales.public.loadError")}</h1>
          {failure === "notFound" ? (
            <p className="text-muted-foreground">{t("sales.public.notFoundHint")}</p>
          ) : (
            <Button type="button" variant="outline" onClick={() => { setFailure(null); setAttempt((count) => count + 1) }}>{t("sales.public.retry")}</Button>
          )}
        </div>
      ) : !sales ? (
        <p className="m-auto text-sm text-muted-foreground" role="status">{t("sales.public.loading")}</p>
      ) : (
        <>
          <header className="grid gap-4">
            <h1 className="text-3xl font-bold">{title}</h1>
            {sales.description && <p className="max-w-prose whitespace-pre-line break-words text-muted-foreground">{sales.description}</p>}
          </header>
          {sales.offers.length + sales.kits.length === 0 && (
            <p className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("sales.public.empty")}</p>
          )}
          {[
            { key: "kits", items: sales.kits },
            { key: "articles", items: sales.offers },
          ].map(({ key, items }) => items.length > 0 && (
            <section key={key} className="grid gap-3" aria-labelledby={`sales-public-${key}`}>
              {/* Without kits there is only one list, which needs no heading for the eye. */}
              <h2 id={`sales-public-${key}`} className={sales.kits.length > 0 ? "text-lg font-semibold" : "sr-only"}>{t(`sales.public.${key}`)}</h2>
              <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {items.map((item) => <PublicOfferCard key={item.id} item={item} sales={sales} />)}
              </ul>
            </section>
          ))}
        </>
      )}
    </main>
  )
}
