import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import { Button } from "@/components/ui/button"

import { purchasesApi, purchasesErrorMessage, type NotedArticles as Page } from "./api"
import { errorClass } from "./styles"

type Props = { note: string; inventory: string; entry: string | null }

/** The articles behind a note of a total, for example those without a price. */
export default function NotedArticles({ note, inventory, entry }: Props) {
  const { t } = useTranslation()
  const [pages, setPages] = useState<Page[]>([])
  // A new object for every try, so a page that failed can be requested again.
  const [wanted, setWanted] = useState({ page: 1 })
  const [error, setError] = useState<unknown>(null)

  useEffect(() => {
    let active = true
    purchasesApi.notedArticles(inventory, note, entry, wanted.page).then((page) => {
      if (!active) return
      setPages((current) => [...current.slice(0, wanted.page - 1), page])
      setError(null)
    }).catch((err: unknown) => {
      if (active) setError(err)
    })
    return () => { active = false }
  }, [inventory, note, entry, wanted])

  const last = pages.at(-1)
  // Something can have changed between two pages.
  const articles = [...new Map(pages.flatMap((page) => page.articles).map((article) => [article.uuid, article])).values()]
  return (
    <div className="grid gap-4 text-sm">
      <Link to={`/app/purchases?${new URLSearchParams({ view: "value", inventory })}`} className="justify-self-start text-primary hover:underline">{t("purchases.value.toOverview")}</Link>
      {error !== null && <p role="alert" className={errorClass}>{purchasesErrorMessage(error, t, "purchases.value.loadError")}</p>}
      {!last ? error === null && <p className="text-muted-foreground">{t("purchases.loading")}</p> : (
        <>
          <h2 className="text-lg font-semibold break-words">
            {t(`purchases.value.notes.${note}`, { count: last.count })}{last.entry_name && ` (${last.entry_name})`}
          </h2>
          <p className="text-muted-foreground">{t(`purchases.value.noteHints.${note}`)}</p>
          {articles.length > 0 && (
            <ul className="divide-y rounded-xl border bg-card">
              {articles.map((article) => (
                <li key={article.uuid} className="p-3">
                  <Link to={`/app/articles/${article.uuid}`} className="font-medium break-words hover:text-primary">
                    {article.quantity > 1 ? `${article.quantity} × ${article.name}` : article.name}
                  </Link>
                  {article.place.length > 0 && <p className="break-words text-muted-foreground">{article.place.join(" › ")}</p>}
                </li>
              ))}
            </ul>
          )}
          {last.page < last.pages && (
            <Button type="button" variant="outline" className="justify-self-center" disabled={error === null && wanted.page > last.page} onClick={() => { setError(null); setWanted({ page: last.page + 1 }) }}>
              {t("purchases.showMore", { shown: articles.length, count: last.count })}
            </Button>
          )}
        </>
      )}
    </div>
  )
}
