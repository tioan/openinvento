import { ArrowLeft } from "lucide-react"
import { Link, type To } from "react-router"
import { cn } from "cn"

/** Where the link leads, or what a click does where the parent is not a page of its own (a section of a settings page). */
export type BackLinkProps = { label: string; className?: string } & ({ to: To } | { onClick: () => void })

/**
 * The way back to the parent page: a muted link with an arrow above the title, as on the area, box and article pages.
 * The label is the title of the parent page ("Loans"). Pages with `BaseScreen` pass it as `back`.
 */
export default function BackLink({ label, className, ...target }: BackLinkProps) {
  const classes = cn("mb-5 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground", className)
  const content = <><ArrowLeft className="size-4" />{label}</>
  if ("to" in target) return <Link to={target.to} className={classes}>{content}</Link>
  return <button type="button" className={cn("cursor-pointer", classes)} onClick={target.onClick}>{content}</button>
}
