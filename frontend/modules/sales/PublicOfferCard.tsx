import { useTranslation } from "react-i18next"
import { CheckIcon, CircleCheckIcon, ClockIcon, DoorOpenIcon, ImageIcon, PackageOpenIcon, PlusIcon } from "lucide-react"

import CardPhotos from "@/components/filtered-list/CardPhotos"
import { VisitorNote } from "@/components/notes"
import { Button } from "@/components/ui/button"

import type { PublicArticle, PublicKit, PublicSales } from "./api"
import { priceLabel } from "./prices"

const linkClass = "underline underline-offset-4 hover:text-primary"

type PublicOfferCardProps = {
  item: PublicArticle | PublicKit
  sales: PublicSales
  keepPhotos: boolean
  // Where it is, as far as the owner released it.
  room: string
  // A link to another card was clicked. The card may not be there yet.
  onLink: (id: string) => void
  onOpenPhotos: () => void
  // Missing while visitors can't ask for anything.
  requesting?: {
    // Whether the visitor already chose something and picks more.
    collecting: boolean
    chosen: boolean
    // Nothing more can be added.
    full: boolean
    onChange: (chosen: boolean) => void
  }
}

/** One article or kit on the public sales page. A kit and its articles link to each other. */
export default function PublicOfferCard({ item, sales, keepPhotos, room, onLink, onOpenPhotos, requesting }: PublicOfferCardProps) {
  const { t, i18n } = useTranslation()
  const kit = "items" in item ? item : null
  const article = "items" in item ? null : item
  // A kit has no photo of its own, so it shows the ones of its articles on this page.
  const articles = article ? [article] : (kit?.items ?? []).flatMap(({ offer }) => sales.offers.find(({ id }) => id === offer) ?? [])
  const PlaceholderIcon = kit ? PackageOpenIcon : ImageIcon
  const StateIcon = item.state === "available" ? CircleCheckIcon : ClockIcon
  return (
    <li id={`offer-${item.id}`} className="flex scroll-mt-4 flex-col overflow-hidden rounded-xl border bg-card text-card-foreground target:border-primary target:ring-2 target:ring-primary/40">
      <CardPhotos
        name={item.name} articles={articles} keep={keepPhotos} onOpen={onOpenPhotos}
        placeholder={<div className="flex aspect-[4/3] w-full items-center justify-center bg-muted/40"><PlaceholderIcon className="size-8 text-muted-foreground" /></div>}
      />
      <div className="grid gap-1.5 p-3 text-sm">
        <h3 className="text-base font-medium break-words">{item.name}</h3>
        <p className="text-base">{article?.only_in_kits ? t("sales.public.onlyInKits") : priceLabel(item, sales.currency, t, i18n.language)}</p>
        <p className={`flex items-center gap-1.5 ${item.state === "available" ? "text-emerald-700 dark:text-emerald-400" : "text-muted-foreground"}`}>
          <StateIcon className="size-4 shrink-0" />{t(`sales.public.state.${item.state}`)}
          {" · "}{t(kit ? "sales.public.kitCount" : "sales.public.pieces", { count: item.pieces })}
        </p>
        {room && <p className="flex items-center gap-1.5 text-muted-foreground"><DoorOpenIcon className="size-4 shrink-0" />{room}</p>}
        <VisitorNote clamp text={item.note} />
        {article && article.kits.length > 0 && (
          <p className="break-words text-muted-foreground">
            {t("sales.public.partOf")}{" "}
            {article.kits.map(({ id, name }, index) => <span key={id}>{index > 0 && ", "}<a href={`#offer-${id}`} className={linkClass} onClick={() => onLink(id)}>{name}</a></span>)}
          </p>
        )}
        {kit && (
          <ul className="list-disc pl-5 text-muted-foreground">
            {kit.items.map(({ name, quantity, offer }, index) => (
              <li key={index} className="break-words">
                {offer ? <a href={`#offer-${offer}`} className={linkClass} onClick={() => onLink(offer)}>{name}</a> : name}{quantity > 1 && ` × ${quantity}`}
              </li>
            ))}
          </ul>
        )}
      </div>
      {requesting && !article?.only_in_kits && (
        <div className="mt-auto p-3 pt-0">
          {requesting.collecting ? (
            <Button
              type="button" size="sm" className="h-auto min-h-8 w-full py-1 whitespace-normal" variant={requesting.chosen ? "default" : "outline"}
              aria-pressed={requesting.chosen} aria-label={t("sales.requests.addNamed", { name: item.name })}
              disabled={requesting.full && !requesting.chosen} onClick={() => requesting.onChange(!requesting.chosen)}
            >
              {requesting.chosen ? <CheckIcon /> : <PlusIcon />}{t(requesting.chosen ? "sales.requests.added" : "sales.requests.add")}
            </Button>
          ) : (
            <Button type="button" size="sm" className="h-auto min-h-8 w-full py-1 whitespace-normal" variant="outline" aria-label={t("sales.requests.interestedIn", { name: item.name })} onClick={() => requesting.onChange(true)}>
              {t("sales.requests.interested")}
            </Button>
          )}
        </div>
      )}
    </li>
  )
}
