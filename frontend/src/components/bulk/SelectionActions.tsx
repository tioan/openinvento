import { useState } from "react"
import { useTranslation } from "react-i18next"
import { ChevronUp, type LucideIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { useIsMobile } from "@/hooks/use-mobile"

export type SelectionAction = {
  key: string
  label: string
  icon: LucideIcon
  primary: boolean
  destructive: boolean
  /** Why it doesn't work for what is selected. */
  problem: string
  run: () => void
}

/** The actions of the bar: the most used ones as buttons and the rest in a menu, on a phone all of them in a sheet. */
export function SelectionActions({ actions, disabled }: { actions: SelectionAction[]; disabled: boolean }) {
  const { t } = useTranslation()
  const isMobile = useIsMobile()
  const [open, setOpen] = useState(false)
  if (actions.length === 0) return null

  if (isMobile) return (
    <>
      <Button type="button" size="sm" disabled={disabled} aria-haspopup="dialog" onClick={() => setOpen(true)}>
        {t("inventory.selection.actions")}<ChevronUp />
      </Button>
      <Sheet open={open} onOpenChange={setOpen}>
        <SheetContent side="bottom" className="max-h-[85dvh] overflow-y-auto rounded-t-xl p-4 pb-[max(1rem,env(safe-area-inset-bottom))]">
          <SheetHeader className="p-0"><SheetTitle className="pr-10">{t("inventory.selection.label")}</SheetTitle></SheetHeader>
          <div className="grid gap-1">
            {actions.map(({ key, label, icon: Icon, destructive, problem, run }) => (
              <Button key={key} type="button" variant={destructive ? "destructive" : "ghost"} className="h-auto min-h-11 justify-start gap-3 text-left whitespace-normal" disabled={problem !== ""} onClick={() => { setOpen(false); run() }}>
                <Icon />
                <span className="grid"><span>{label}</span>{problem && <span className="text-xs font-normal">{problem}</span>}</span>
              </Button>
            ))}
          </div>
        </SheetContent>
      </Sheet>
    </>
  )

  const primary = actions.filter((action) => action.primary)
  const others = actions.filter((action) => !action.primary)
  return (
    <>
      {primary.map(({ key, label, icon: Icon, destructive, problem, run }) => (
        <Button key={key} type="button" size="sm" variant={destructive ? "destructive" : "default"} disabled={disabled || problem !== ""} onClick={run}><Icon />{label}</Button>
      ))}
      {others.length > 0 && (
        <DropdownMenu>
          <DropdownMenuTrigger render={<Button type="button" variant="outline" size="sm" disabled={disabled} />}>
            {t("inventory.selection.more")}<ChevronUp />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" side="top" className="w-auto max-w-80">
            {others.map(({ key, label, icon: Icon, destructive, problem, run }) => (
              <DropdownMenuItem key={key} variant={destructive ? "destructive" : "default"} disabled={problem !== ""} onClick={run}>
                <Icon />
                <span className="grid"><span>{label}</span>{problem && <span className="text-xs">{problem}</span>}</span>
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </>
  )
}
