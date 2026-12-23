import { useEffect, useId, useState, type ChangeEvent, type FormEvent } from "react"
import { Check, Download, FileText, Paperclip, Pencil, Trash2, Upload, X } from "lucide-react"
import { useTranslation } from "react-i18next"

import { ArticleImageGallery } from "@/components/inventory/article-image-gallery"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { getMediaUrl } from "@/utils/api/base"
import { inventoryApi, type ArticleAttachment } from "@/utils/api/inventory"

const DOCUMENT_TYPES = ".pdf,.doc,.docx,.odt,.txt,.rtf,.xls,.xlsx,.csv,.ppt,.pptx,.zip"
const NAME_MAX_LENGTH = 255

/** A document that is chosen but not uploaded yet, so its name can still be changed. */
type PendingDocument = { id: number; file: File; name: string }

let nextPendingId = 0

/** The attachments of an entry. Every change is saved at once, separately from the form of the page. */
export function EntryAttachments({ entry }: { entry: string }) {
  const { t, i18n } = useTranslation()
  const id = useId()
  const [attachments, setAttachments] = useState<ArticleAttachment[] | null>(null)
  const [pending, setPending] = useState<PendingDocument[]>([])
  const [editing, setEditing] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")

  useEffect(() => {
    let active = true
    inventoryApi.listArticleAttachments(entry)
      .then((loaded) => { if (active) setAttachments(loaded) })
      .catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : t("articles.page.attachments.loadError")) })
    return () => { active = false }
  }, [entry, t])

  const documents = attachments?.filter((attachment) => !attachment.is_image) ?? []
  const images = attachments?.filter((attachment) => attachment.is_image) ?? []

  function documentLabel(attachment: ArticleAttachment) {
    return attachment.name || t("articles.page.attachments.unnamed", {
      type: attachment.extension.toUpperCase(),
      date: new Date(attachment.created_at).toLocaleDateString(i18n.language),
    })
  }

  async function run(action: () => Promise<void>, fallback: string) {
    setBusy(true)
    setError("")
    try {
      await action()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : fallback)
    } finally {
      setBusy(false)
    }
  }

  async function upload(file: File, name: string) {
    const uploaded = await inventoryApi.uploadArticleAttachment(entry, file, name)
    setAttachments((current) => [...(current ?? []), uploaded])
  }

  function chooseDocuments(event: ChangeEvent<HTMLInputElement>) {
    const chosen = Array.from(event.target.files ?? [], (file) => ({
      id: nextPendingId++, file, name: file.name.replace(/\.[^.]+$/, "").slice(0, NAME_MAX_LENGTH),
    }))
    event.target.value = ""
    setPending((current) => [...current, ...chosen])
  }

  function uploadDocuments(event: FormEvent) {
    event.preventDefault()
    void run(async () => {
      for (const document of pending) {
        await upload(document.file, document.name)
        setPending((current) => current.filter((item) => item.id !== document.id))
      }
    }, t("articles.page.attachments.uploadError"))
  }

  function uploadImages(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files ?? [])
    event.target.value = ""
    void run(async () => {
      for (const file of files) await upload(file, "")
    }, t("articles.page.attachments.uploadError"))
  }

  function rename(attachment: ArticleAttachment, name: string) {
    void run(async () => {
      const renamed = await inventoryApi.renameArticleAttachment(attachment.id, name)
      setAttachments((current) => current?.map((item) => item.id === renamed.id ? renamed : item) ?? null)
      setEditing(null)
    }, t("articles.page.attachments.renameError"))
  }

  function remove(attachment: ArticleAttachment) {
    void run(async () => {
      await inventoryApi.removeArticleAttachment(attachment.id)
      setAttachments((current) => current?.filter((item) => item.id !== attachment.id) ?? null)
    }, t("articles.page.attachments.deleteError"))
  }

  return (
    <section className="mt-8 grid gap-4 rounded-xl border bg-muted/15 p-4 sm:p-5" aria-labelledby={`${id}-heading`}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id={`${id}-heading`} className="flex items-center gap-2 text-sm font-semibold"><Paperclip className="size-4" />{t("articles.page.attachments.title")}</h2>
        <input id={`${id}-documents`} type="file" accept={DOCUMENT_TYPES} multiple onChange={chooseDocuments} className="peer sr-only" disabled={busy} />
        <label htmlFor={`${id}-documents`} className="inline-flex h-8 cursor-pointer items-center gap-2 rounded-lg bg-secondary px-3 text-sm font-medium text-secondary-foreground peer-focus-visible:ring-3 peer-focus-visible:ring-ring/50 peer-disabled:opacity-50 hover:bg-secondary/80">
          <Upload className="size-4" />{busy ? t("articles.page.attachments.uploading") : t("articles.page.attachments.add")}
        </label>
      </div>
      {error && <p role="alert" className="rounded-lg bg-destructive/10 p-3 text-sm break-words text-destructive">{error}</p>}
      {pending.length > 0 && (
        <form onSubmit={uploadDocuments} className="grid gap-3 rounded-lg border border-dashed bg-background p-3">
          <p className="text-sm text-muted-foreground">{t("articles.page.attachments.nameHint")}</p>
          {pending.map((document) => (
            <div key={document.id} className="flex min-w-0 items-center gap-2">
              <Input
                value={document.name}
                maxLength={NAME_MAX_LENGTH}
                aria-label={t("articles.page.attachments.nameOf", { name: document.file.name })}
                onChange={(event) => setPending((current) => current.map((item) => item.id === document.id ? { ...item, name: event.target.value } : item))}
              />
              <Button type="button" variant="ghost" size="icon-sm" disabled={busy} aria-label={t("articles.page.attachments.dismiss", { name: document.file.name })} onClick={() => setPending((current) => current.filter((item) => item.id !== document.id))}><X /></Button>
            </div>
          ))}
          <Button type="submit" size="sm" className="justify-self-start" disabled={busy}><Upload />{t("articles.page.attachments.upload")}</Button>
        </form>
      )}
      {attachments !== null && documents.length === 0 && pending.length === 0 && <p className="text-sm text-muted-foreground">{t("articles.page.attachments.empty")}</p>}
      {documents.length > 0 && (
        <ul className="grid gap-2">
          {documents.map((attachment) => {
            const name = documentLabel(attachment)
            return (
              <li key={attachment.id} className="flex min-w-0 items-center gap-1 rounded-lg border bg-background p-3">
                <FileText className="mr-2 size-5 shrink-0 text-muted-foreground" />
                {editing === attachment.id ? (
                  <AttachmentNameForm label={t("articles.page.attachments.nameOf", { name })} name={attachment.name} busy={busy} onSave={(value) => rename(attachment, value)} onCancel={() => setEditing(null)} />
                ) : (
                  <>
                    <span className="min-w-0 flex-1 truncate text-sm">{name}<span className="ml-2 text-xs text-muted-foreground">{attachment.name && `${attachment.extension.toUpperCase()} · `}{(attachment.size / 1024).toFixed(0)} KB</span></span>
                    <button type="button" className="rounded-md p-2 text-muted-foreground hover:bg-muted hover:text-foreground" onClick={() => setEditing(attachment.id)} aria-label={t("articles.page.attachments.rename", { name })}><Pencil className="size-4" /></button>
                    <a className="rounded-md p-2 text-muted-foreground hover:bg-muted hover:text-foreground" href={getMediaUrl(attachment.url) ?? undefined} download aria-label={t("articles.page.attachments.download", { name })}><Download className="size-4" /></a>
                    <button type="button" className="rounded-md p-2 text-muted-foreground hover:bg-destructive/10 hover:text-destructive" disabled={busy} onClick={() => remove(attachment)} aria-label={t("articles.page.attachments.remove", { name })}><Trash2 className="size-4" /></button>
                  </>
                )}
              </li>
            )
          })}
        </ul>
      )}
      <div className="flex items-center justify-between gap-3 border-t pt-4">
        <h3 className="text-sm font-semibold">{t("articles.page.attachments.images")}</h3>
        <input id={`${id}-images`} type="file" accept=".jpg,.jpeg,.png" multiple onChange={uploadImages} className="peer sr-only" disabled={busy} />
        <label htmlFor={`${id}-images`} className="inline-flex h-8 cursor-pointer items-center rounded-lg border px-3 text-sm font-medium peer-focus-visible:ring-3 peer-focus-visible:ring-ring/50 peer-disabled:opacity-50 hover:bg-muted">
          {t("articles.page.attachments.addImages")}
        </label>
      </div>
      <ArticleImageGallery images={images} onRemove={remove} />
    </section>
  )
}

function AttachmentNameForm({ label, name, busy, onSave, onCancel }: {
  label: string
  name: string
  busy: boolean
  onSave: (name: string) => void
  onCancel: () => void
}) {
  const { t } = useTranslation()
  const [value, setValue] = useState(name)
  return (
    <form className="flex min-w-0 flex-1 items-center gap-1" onSubmit={(event) => { event.preventDefault(); onSave(value) }}>
      <Input autoFocus value={value} maxLength={NAME_MAX_LENGTH} aria-label={label} onChange={(event) => setValue(event.target.value)} onKeyDown={(event) => { if (event.key === "Escape") onCancel() }} />
      <Button type="submit" variant="ghost" size="icon-sm" disabled={busy} aria-label={t("save")}><Check /></Button>
      <Button type="button" variant="ghost" size="icon-sm" disabled={busy} aria-label={t("actions.cancel")} onClick={onCancel}><X /></Button>
    </form>
  )
}
