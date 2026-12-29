import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import { Button } from "@/components/ui/button"
import BaseScreen from "@/layouts/BaseScreen"

import { collectionErrorMessage } from "./api"

type CollectionNotLoadedProps = {
  notFound: boolean
  loadError: unknown
  onRetry: () => void
}

/** What a page about one collection shows without it: it is gone, still loading, or could not be loaded. */
export default function CollectionNotLoaded({ notFound, loadError, onRetry }: CollectionNotLoadedProps) {
  const { t } = useTranslation()

  if (notFound) {
    return (
      <BaseScreen title={t("collections.notFound")}>
        <Link to="/app/collections" className="text-sm text-primary underline-offset-4 hover:underline">{t("collections.back")}</Link>
      </BaseScreen>
    )
  }
  if (loadError === null) return <p className="text-sm text-muted-foreground">{t("collections.loading")}</p>
  return (
    <div className="flex flex-col items-start gap-3">
      <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{collectionErrorMessage(loadError, t, "collections.errors.loadOne")}</p>
      <Button type="button" variant="outline" onClick={onRetry}>{t("collections.retry")}</Button>
    </div>
  )
}
