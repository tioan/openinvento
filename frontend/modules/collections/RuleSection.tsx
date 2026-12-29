import { useTranslation } from "react-i18next"

import type { CollectionDetail } from "./api"

/** The rule of a collection: which tags bring entries in, and what that means for the public view. */
export default function RuleSection({ collection }: { collection: CollectionDetail }) {
  const { t } = useTranslation()
  if (collection.rule_tag_details.length === 0) return null

  return (
    <section className="grid gap-1.5 text-sm" data-testid="collection-rule">
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="text-muted-foreground">{t("collections.rule.shown")}</span>
        {collection.rule_tag_details.map((tag) => (
          <span key={tag.uuid} className="rounded-full border px-2 py-1 text-xs break-words" style={{ borderColor: tag.color, backgroundColor: `${tag.color}18` }}>{tag.name}</span>
        ))}
      </div>
      {collection.is_public && (
        <p className="text-muted-foreground">{t(collection.edit_mode === "shared" ? "collections.public.ruleShared" : "collections.public.ruleOwner")}</p>
      )}
    </section>
  )
}
