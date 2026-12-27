import { useCallback, useState } from "react"
import { useTranslation } from "react-i18next"
import { useMatch } from "react-router"

import { BulkDialog } from "@/components/bulk/BulkDialog"
import { SelectField } from "@/components/bulk/SelectField"
import { useLoaded } from "@/hooks/use-loaded"
import type { ListActionProps } from "@/slots/slot-manager"

import { collectionErrorMessage, collectionsApi } from "./api"
import { inTreeOrder, pathName } from "./tree"

/** Takes the entries that somebody selected in a list out of one of the collections of their inventory. */
export default function RemoveSelectedDialog({ entries, onClose, onDeselect }: ListActionProps) {
  const { t } = useTranslation()
  const [picked, setPicked] = useState("")
  // On the page of a collection, that one is meant.
  const shown = useMatch("/app/collections/:collectionId")?.params.collectionId
  // All entries of a list are in the same inventory.
  const firstEntry = entries[0].uuid
  const load = useCallback(() => collectionsApi.forEntry(firstEntry), [firstEntry])
  const { data, error } = useLoaded(load)
  const collections = data && inTreeOrder(data).filter(({ collection }) => collection.permissions.can_edit)
  const chosen = picked || (collections?.find(({ collection }) => collection.uuid === shown)?.collection.uuid ?? "")

  return (
    <BulkDialog
      title={t("collections.removeSelected.title")}
      description={t("collections.removeSelected.description", { count: entries.length })}
      submitLabel={t("collections.removeSelected.submit")}
      loadError={error}
      disabled={!chosen}
      submit={() => collectionsApi.removeEntries(chosen, entries.map(({ uuid }) => uuid))}
      errorMessage={(reason) => collectionErrorMessage(reason, t, "collections.removeSelected.failed")}
      onClose={onClose}
      onDeselect={onDeselect}
    >
      {collections?.length === 0
        ? <p className="text-sm text-muted-foreground">{t("collections.addSelected.none")}</p>
        : <SelectField label={t("collections.addSelected.collection")} value={chosen} onChange={setPicked} disabled={!collections}>
          <option value="" disabled>{t(collections || error ? "collections.addSelected.choose" : "collections.loading")}</option>
          {collections?.map((node) => <option key={node.collection.uuid} value={node.collection.uuid}>{pathName(node)}</option>)}
        </SelectField>}
    </BulkDialog>
  )
}
