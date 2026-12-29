import { useEffect, useRef, useState } from "react"
import { useTranslation } from "react-i18next"
import { Link, useNavigate, useParams } from "react-router"

import BaseScreen from "@/layouts/BaseScreen"

import { collectionErrorMessage, collectionsApi, type Collection } from "./api"
import CollectionNotLoaded from "./CollectionNotLoaded"
import DangerSection from "./DangerSection"
import OwnershipSection from "./OwnershipSection"
import PublicViewSection from "./PublicViewSection"
import { useCollection } from "./useCollection"

export default function CollectionSettingsPage() {
  const { collectionId = "" } = useParams()
  // A new page per collection keeps one collection's choices off the next.
  return <CollectionSettings key={collectionId} uuid={collectionId} />
}

/** The settings of one collection: its public view, who owns and edits it, and for the owner the way to delete it. */
function CollectionSettings({ uuid }: { uuid: string }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { collection, notFound, loadError, error, busy, run, reload, retry } = useCollection(uuid)
  // All collections of the inventory: making this one public names the public one above it.
  const [collections, setCollections] = useState<Collection[]>([])
  const [collectionsError, setCollectionsError] = useState<unknown>(null)
  const inventory = collection?.inventory
  // A deletion that ends after leaving this page must not navigate away from the next one.
  const mounted = useRef(false)
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  useEffect(() => {
    if (!inventory) return
    let active = true
    collectionsApi.list(inventory).then((loaded) => {
      if (!active) return
      setCollections(loaded)
      setCollectionsError(null)
    }).catch((err: unknown) => { if (active) setCollectionsError(err) })
    return () => { active = false }
  }, [inventory])

  if (!collection) return <CollectionNotLoaded notFound={notFound} loadError={loadError} onRetry={retry} />

  const alertClass = "rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive"

  return (
    <BaseScreen title={t("collections.settings.title")} eyebrow={collection.name}>
      <div className="flex w-full flex-col gap-8">
        <Link to={`/app/collections/${collection.uuid}`} className="self-start text-sm text-primary underline-offset-4 hover:underline">{t("collections.settings.back")}</Link>
        {error && <p className={alertClass} role="alert">{error}</p>}
        {collectionsError !== null && <p className={alertClass} role="alert">{collectionErrorMessage(collectionsError, t, "collections.errors.load")}</p>}
        <PublicViewSection collection={collection} collections={collections} busy={busy} run={run} />
        <OwnershipSection collection={collection} busy={busy} run={run} reload={reload} />
        {collection.permissions.is_owner && <DangerSection collection={collection} busy={busy} run={run} onDeleted={() => { if (mounted.current) navigate("/app/collections") }} />}
      </div>
    </BaseScreen>
  )
}
