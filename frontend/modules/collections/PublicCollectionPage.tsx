import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { useParams } from "react-router"

import { Button } from "@/components/ui/button"
import { ApiError, getApiUrl } from "@/utils/api/base"

import { collectionsApi, type PublicCollection, type PublicCollectionEntry } from "./api"
import LoanRequestDialog from "./LoanRequestDialog"
import PublicEntryCard from "./PublicEntryCard"
import RememberedRequests from "./RememberedRequests"

/** The public view of a collection at /public/collections/<token>, the same for everyone, signed in or not. */
export default function PublicCollectionPage() {
  const { token = "" } = useParams()
  // A new page per link, so one collection never shows under another's link.
  return <PublicCollectionView key={token} token={token} />
}

function PublicCollectionView({ token }: { token: string }) {
  const { t } = useTranslation()
  const [collection, setCollection] = useState<PublicCollection | null>(null)
  const [failure, setFailure] = useState<"notFound" | "error" | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [asking, setAsking] = useState<PublicCollectionEntry | null>(null)

  useEffect(() => {
    let active = true
    collectionsApi.publicView(token).then((loaded) => {
      if (active) setCollection(loaded)
    }).catch((err: unknown) => {
      if (active) setFailure(err instanceof ApiError && err.status === 404 ? "notFound" : "error")
    })
    return () => { active = false }
  }, [token, attempt])

  const name = collection?.name
  useEffect(() => {
    if (!name) return
    const previous = document.title
    document.title = name
    return () => { document.title = previous }
  }, [name])

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-5xl flex-col gap-8 px-4 py-8 sm:px-6 sm:py-12">
      {/* Whoever has the link can open the page, but search engines shouldn't list it. */}
      <meta name="robots" content="noindex" />
      {failure ? (
        <div className="m-auto grid max-w-md justify-items-center gap-3 text-center">
          <h1 className="text-2xl font-bold">{t(failure === "notFound" ? "collections.public.notFound" : "collections.errors.loadOne")}</h1>
          {failure === "notFound" ? (
            <p className="text-muted-foreground">{t("collections.public.notFoundHint")}</p>
          ) : (
            <Button type="button" variant="outline" onClick={() => { setFailure(null); setAttempt((count) => count + 1) }}>{t("collections.retry")}</Button>
          )}
        </div>
      ) : !collection ? (
        <p className="m-auto text-sm text-muted-foreground" role="status">{t("collections.public.loading")}</p>
      ) : (
        <>
          <header className="grid gap-4">
            {collection.cover && <img src={getApiUrl(collection.cover)} alt="" className="max-h-72 w-full rounded-xl border object-cover" />}
            <h1 className="text-3xl font-bold break-words">{collection.name}</h1>
            {collection.description && <p className="max-w-prose whitespace-pre-line break-words text-muted-foreground">{collection.description}</p>}
          </header>
          <RememberedRequests />
          {collection.entries.length === 0 ? (
            <p className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("collections.public.empty")}</p>
          ) : (
            <ul className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4">
              {collection.entries.map((entry) => (
                <PublicEntryCard key={entry.id} entry={entry} onAsk={collection.requests ? () => setAsking(entry) : undefined} />
              ))}
            </ul>
          )}
          {collection.requests && asking && (
            <LoanRequestDialog token={token} entry={asking} info={collection.requests} onClose={() => setAsking(null)} />
          )}
        </>
      )}
    </main>
  )
}
