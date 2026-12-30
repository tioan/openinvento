import type { ReactNode } from "react"
import { Save } from "lucide-react"

import { Button } from "@/components/ui/button"

type SaveBarProps = {
  /** The id of the form that the button submits. */
  form: string
  saving: boolean
  error?: string
  children: ReactNode
}

/**
 * Keeps the save button of a long page in reach: the bar stays at the lower edge of the screen while the page scrolls.
 * It has to be the last child of the page, and it shows the error, which would be out of sight at the top.
 * On a phone it takes the place of the MobileTabBar.
 */
export function SaveBar({ form, saving, error, children }: SaveBarProps) {
  return (
    // The negative margins cancel the padding of the page in AppLayout.
    <div data-save-bar data-bottom-bar className="sticky bottom-0 z-10 -mx-6 mt-6 -mb-28 flex flex-col gap-3 border-t bg-background px-6 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] md:-mb-6">
      {error && <p role="alert" className="rounded-lg bg-destructive/10 p-3 text-sm wrap-anywhere text-destructive">{error}</p>}
      <Button className="h-10 w-full px-8 sm:w-auto sm:self-end" type="submit" form={form} disabled={saving}>
        <Save /> {children}
      </Button>
    </div>
  )
}
