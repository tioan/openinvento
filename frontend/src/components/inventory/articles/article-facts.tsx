import type { ReactNode } from "react"
import { useTranslation } from "react-i18next"

import { FieldFacts } from "@/components/inventory/categories/field-facts"
import { MarkdownContent } from "@/components/ui/markdown-content"
import type { Article, Box, CategoryField } from "@/utils/api/inventory"
import { getBoxOptions } from "@/utils/boxes"
import { getCategoryLabel } from "@/utils/i18n-labels"

type ArticleFactsProps = {
  article: Article
  area?: string
  shelf?: string
  /** The boxes of the area, to name the box with the ones around it. */
  boxes: Box[]
  category?: string
  fields: CategoryField[]
}

/** What the form of an article holds, as text, for those who may not change it. What is empty is left out. */
export function ArticleFacts({ article, area, shelf, boxes, category, fields }: ArticleFactsProps) {
  const { t } = useTranslation()
  const tags = article.tag_details ?? []
  const barcodes = article.barcodes ?? []
  const box = getBoxOptions(boxes).find((option) => option.box.uuid === article.box)?.label
  return (
    <div className="grid gap-6">
      <div className="grid gap-6 lg:grid-cols-2">
        <FactList title={t("articles.page.headings.general")}>
          <Fact label={t("articles.page.fields.quantity")}>{article.quantity}</Fact>
          <Fact label={t("articles.page.fields.identifier")}>{article.identifier}</Fact>
          <Fact label={t("articles.page.fields.description")}>{article.description?.trim() && <MarkdownContent source={article.description} />}</Fact>
          <Fact label={t("inventoryTags.label")}>
            {tags.length > 0 && (
              <span className="flex flex-wrap gap-1.5">
                {tags.map((tag) => <span key={tag.uuid} className="rounded-full border px-2 py-1 text-xs" style={{ borderColor: tag.color, backgroundColor: `${tag.color}18` }}>{tag.name}</span>)}
              </span>
            )}
          </Fact>
          <Fact label={t("articles.page.barcodes.title")}>
            {barcodes.length > 0 && barcodes.map(({ kind, value }) => (
              <span key={`${kind} ${value}`} className="block">{t(`articles.page.barcodes.kinds.${kind}`)} {value}</span>
            ))}
          </Fact>
        </FactList>
        <FactList title={t("articles.page.headings.locationAndCategory")}>
          <Fact label={t("articles.page.fields.area")}>{area ?? t("articles.page.noArea")}</Fact>
          <Fact label={t("articles.page.fields.shelf")}>{shelf}</Fact>
          <Fact label={t("articles.page.fields.box")}>{box}</Fact>
          <Fact label={t("articles.page.fields.category")}>{category && getCategoryLabel(category)}</Fact>
        </FactList>
      </div>
      <FieldFacts fields={fields} values={article.field_values} className="rounded-xl border p-4 sm:p-5" />
    </div>
  )
}

function FactList({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="grid content-start gap-4 rounded-xl border bg-muted/15 p-4 sm:p-5">
      <h2 className="text-sm font-semibold">{title}</h2>
      <dl className="grid gap-4">{children}</dl>
    </section>
  )
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  if (children === undefined || children === null || children === false || children === "") return null
  return (
    <div className="grid gap-1 text-sm">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="wrap-anywhere">{children}</dd>
    </div>
  )
}
