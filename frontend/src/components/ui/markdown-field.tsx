import { useId, useRef, useState, type ComponentProps, type ReactNode } from "react"
import { flushSync } from "react-dom"
import { Tabs } from "@base-ui/react/tabs"
import { Pencil } from "lucide-react"
import { useTranslation } from "react-i18next"
import { cn } from "cn"
import { Button } from "@/components/ui/button"
import { MarkdownContent } from "@/components/ui/markdown-content"

type Mode = "rendered" | "write" | "preview"

type MarkdownFieldProps = Omit<ComponentProps<"textarea">, "children" | "id"> & {
  label: ReactNode
  /** Show a saved text rendered first. Editing then starts with a button. */
  showRendered?: boolean
}

const tabClassName = "h-8 cursor-pointer rounded-md px-3 text-sm font-medium text-muted-foreground outline-none focus-visible:ring-3 focus-visible:ring-ring/50 data-active:bg-background data-active:text-foreground"

/**
 * A textarea for Markdown with a preview. The textarea stays in the document in every mode, because forms read
 * their values from it.
 */
export function MarkdownField({ label, showRendered = false, className, value, defaultValue, onChange, ...props }: MarkdownFieldProps) {
  const { t } = useTranslation()
  const id = useId()
  const labelId = useId()
  const textarea = useRef<HTMLTextAreaElement>(null)
  const [typed, setTyped] = useState(() => String(defaultValue ?? ""))
  // A controlled field follows its value, also when something else than typing changes it.
  const text = value === undefined ? typed : String(value)
  const [mode, setMode] = useState<Mode>(() => (showRendered && text.trim() ? "rendered" : "write"))

  function edit() {
    // The textarea has to be visible before it can take the focus.
    flushSync(() => setMode("write"))
    textarea.current?.focus()
  }

  return (
    <Tabs.Root
      value={mode === "preview" ? "preview" : "write"}
      onValueChange={(tab) => setMode(tab as Mode)}
      className="grid grid-cols-1 gap-1.5"
    >
      <div className="flex min-h-9 flex-wrap items-center justify-between gap-2">
        <label id={labelId} htmlFor={id} className="text-sm font-medium">{label}</label>
        {mode === "rendered" ? (
          <Button type="button" variant="outline" className="h-9 px-3" aria-describedby={labelId} onClick={edit}>
            <Pencil /> {t("markdown.edit")}
          </Button>
        ) : (
          <Tabs.List className="flex gap-0.5 rounded-lg bg-muted p-0.5">
            <Tabs.Tab value="write" className={tabClassName}>{t("markdown.write")}</Tabs.Tab>
            <Tabs.Tab value="preview" className={tabClassName}>{t("markdown.preview")}</Tabs.Tab>
          </Tabs.List>
        )}
      </div>

      {mode === "rendered" && (
        <div role="group" aria-labelledby={labelId} className="rounded-lg border bg-background px-3 py-2">
          <MarkdownContent source={text} />
        </div>
      )}

      <Tabs.Panel value="write" keepMounted className={cn("grid grid-cols-1 gap-1", mode !== "write" && "hidden")}>
        <textarea
          {...props}
          id={id}
          ref={textarea}
          value={value}
          defaultValue={defaultValue}
          onChange={(event) => {
            setTyped(event.target.value)
            onChange?.(event)
          }}
          className={cn("w-full rounded-lg border border-input bg-background px-3 py-2 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50", className)}
        />
        <p className="text-xs text-muted-foreground">{t("markdown.hint")}</p>
      </Tabs.Panel>

      <Tabs.Panel value="preview" className="min-h-32 rounded-lg border bg-background px-3 py-2">
        {text.trim() ? <MarkdownContent source={text} /> : <p className="text-sm text-muted-foreground">{t("markdown.previewEmpty")}</p>}
      </Tabs.Panel>
    </Tabs.Root>
  )
}
