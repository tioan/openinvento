import { useEffect, useId, useRef, useState, type ChangeEvent, type ComponentProps, type FormEvent } from "react"
import { Check, Download, ExternalLink, FileText, Link2, Paperclip, Pencil, Trash2, Upload, X } from "lucide-react"
import { useTranslation } from "react-i18next"

import { askConfirm } from "@/components/confirm/confirm"
import { PhotoViewer } from "@/components/inventory/shared/photo-viewer"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { useCan } from "@/hooks/use-can"
import { useDroppedFiles, usePastedFiles } from "@/hooks/use-incoming-files"
import { getMediaUrl } from "@/utils/api/base"
import { ATTACHMENT_KINDS, inventoryApi, type ArticleAttachment, type AttachmentKind } from "@/utils/api/inventory"
import { attachmentsChange } from "@/utils/entry-changes"

const DOCUMENT_TYPES = [".pdf", ".doc", ".docx", ".odt", ".txt", ".rtf", ".xls", ".xlsx", ".csv", ".ppt", ".pptx", ".zip"]
const IMAGE_TYPES = [".jpg", ".jpeg", ".png"]
const FILE_TYPES = [...DOCUMENT_TYPES, ...IMAGE_TYPES]
const hasType = (file: File, types: string[]) => types.some((type) => file.name.toLowerCase().endsWith(type))
const NAME_MAX_LENGTH = 255

/** A file that is chosen but not uploaded yet, so its name can still be changed. */
type PendingFile = { id: number; file: File; name: string; kind: AttachmentKind }

let nextPendingId = 0

/** The attachments of an entry. Every change is saved at once, separately from the form of the page. */
export function EntryAttachments({ entry }: { entry: string }) {
  const { t, i18n } = useTranslation()
  const canEdit = useCan("edit")
  const id = useId()
  const [attachments, setAttachments] = useState<ArticleAttachment[] | null>(null)
  const [pending, setPending] = useState<PendingFile[]>([])
  const [addingLink, setAddingLink] = useState(false)
  const [openImage, setOpenImage] = useState<number | null>(null)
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

  const groups = ATTACHMENT_KINDS
    .map((kind) => ({ kind, items: attachments?.filter((attachment) => attachment.kind === kind) ?? [] }))
    .filter((group) => group.items.length > 0)
  const images = groups.flatMap((group) => group.items).filter((attachment) => attachment.is_image)

  function attachmentLabel(attachment: ArticleAttachment) {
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
      // Also after an error: some of several files can be uploaded by then.
      attachmentsChange.announce(entry)
      setBusy(false)
    }
  }

  async function upload(file: File, name: string, kind: AttachmentKind) {
    const uploaded = await inventoryApi.uploadArticleAttachment(entry, file, name, kind)
    setAttachments((current) => [...(current ?? []), uploaded])
  }

  /** Keep files, which can be of any type, until they are uploaded. */
  function choose(files: File[]) {
    if (!canEdit || busy) return
    const accepted = files.filter((file) => hasType(file, FILE_TYPES))
    const refused = files.filter((file) => !accepted.includes(file))
    // An image gets no name by itself, because the names of image files say little and can be personal.
    const chosen = accepted.map((file) => hasType(file, IMAGE_TYPES)
      ? { id: nextPendingId++, file, name: "", kind: "photo" as const }
      : { id: nextPendingId++, file, name: file.name.replace(/\.[^.]+$/, "").slice(0, NAME_MAX_LENGTH), kind: "other" as const })
    setPending((current) => [...current, ...chosen])
    setError(refused.length > 0 ? t("articles.page.attachments.wrongType", { names: refused.map((file) => file.name).join(", ") }) : "")
  }

  const section = useRef<HTMLElement>(null)
  const { dragging, props: dropProps } = useDroppedFiles(choose, !canEdit || busy)
  usePastedFiles((files, target) => {
    // Elsewhere on the page, pictures go to the photos.
    const own = section.current?.contains(target) ? files : files.filter((file) => !file.type.startsWith("image/"))
    if (own.length > 0) choose(own)
  })

  /** The files of an input, which is emptied so that the same file can be chosen again. */
  function takeFiles(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files ?? [])
    event.target.value = ""
    return files
  }

  function changePending(id: number, changes: Partial<PendingFile>) {
    setPending((current) => current.map((item) => item.id === id ? { ...item, ...changes } : item))
  }

  function addLink(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const value = (key: string) => form.get(key)?.toString().trim() ?? ""
    void run(async () => {
      const added = await inventoryApi.addArticleLink(entry, { link: value("link"), name: value("name"), kind: value("kind") as AttachmentKind })
      setAttachments((current) => [...(current ?? []), added])
      setAddingLink(false)
    }, t("articles.page.attachments.linkError"))
  }

  function uploadPending(event: FormEvent) {
    event.preventDefault()
    void run(async () => {
      for (const { id, file, name, kind } of pending) {
        await upload(file, name, kind)
        setPending((current) => current.filter((item) => item.id !== id))
      }
    }, t("articles.page.attachments.uploadError"))
  }

  function change(attachment: ArticleAttachment, name: string, kind: AttachmentKind) {
    void run(async () => {
      const changed = await inventoryApi.changeArticleAttachment(attachment.id, { name, kind })
      setAttachments((current) => current?.map((item) => item.id === changed.id ? changed : item) ?? null)
      setEditing(null)
    }, t("articles.page.attachments.changeError"))
  }

  async function remove(attachment: ArticleAttachment) {
    if (!await askConfirm({
      title: t("articles.page.attachments.removeQuestion.title"),
      text: t(`articles.page.attachments.removeQuestion.${attachment.link ? "textLink" : "text"}`, { name: attachmentLabel(attachment) }),
      action: t("actions.remove"),
      destructive: true,
    })) return
    void run(async () => {
      await inventoryApi.removeArticleAttachment(attachment.id)
      setAttachments((current) => current?.filter((item) => item.id !== attachment.id) ?? null)
    }, t("articles.page.attachments.deleteError"))
  }

  // Without anything to see or to add, there is no use in a card.
  if (!canEdit && !error && !attachments?.length) return null

  return (
    <section ref={section} data-entry-attachments {...dropProps} data-dragging={dragging || undefined} className="grid gap-4 rounded-xl border bg-muted/15 p-4 data-dragging:border-primary data-dragging:bg-primary/5 sm:p-5" aria-labelledby={`${id}-heading`}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id={`${id}-heading`} className="flex items-center gap-2 text-sm font-semibold"><Paperclip className="size-4" />{t("articles.page.attachments.title")}</h2>
        {canEdit && <div className="flex flex-wrap items-center gap-2">
          <Button type="button" variant="outline" disabled={busy} aria-expanded={addingLink} onClick={() => setAddingLink((open) => !open)}><Link2 />{t("articles.page.attachments.addLink")}</Button>
          <input id={`${id}-files`} type="file" accept={FILE_TYPES.join()} multiple onChange={(event) => choose(takeFiles(event))} className="peer sr-only" disabled={busy} />
          <label htmlFor={`${id}-files`} className="inline-flex h-8 cursor-pointer items-center gap-2 rounded-lg bg-secondary px-3 text-sm font-medium text-secondary-foreground peer-focus-visible:ring-3 peer-focus-visible:ring-ring/50 peer-disabled:opacity-50 hover:bg-secondary/80">
            <Upload className="size-4" />{busy ? t("articles.page.attachments.uploading") : t("articles.page.attachments.add")}
          </label>
        </div>}
      </div>
      {canEdit && <p className="hidden text-sm text-muted-foreground pointer-fine:block">{t("articles.page.attachments.dropHint")}</p>}
      {error && <p role="alert" className="rounded-lg bg-destructive/10 p-3 text-sm break-words text-destructive">{error}</p>}
      {canEdit && addingLink && (
        <form onSubmit={addLink} className="grid gap-3 rounded-lg border border-dashed bg-background p-3 sm:grid-cols-2">
          <label className="grid gap-1.5 text-sm font-medium sm:col-span-2">{t("articles.page.attachments.linkAddress")}<Input autoFocus name="link" type="url" required maxLength={2000} pattern="https?://.+" placeholder="https://" /></label>
          <label className="grid gap-1.5 text-sm font-medium">{t("articles.page.attachments.linkName")}<Input name="name" required maxLength={NAME_MAX_LENGTH} /></label>
          <label className="grid gap-1.5 text-sm font-medium">{t("articles.page.attachments.kind")}<KindSelect name="kind" defaultValue="other" /></label>
          <div className="flex gap-2 sm:col-span-2">
            <Button type="submit" size="sm" disabled={busy}><Link2 />{t("articles.page.attachments.addLink")}</Button>
            <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => setAddingLink(false)}>{t("actions.cancel")}</Button>
          </div>
        </form>
      )}
      {canEdit && pending.length > 0 && (
        <form onSubmit={uploadPending} className="grid gap-3 rounded-lg border border-dashed bg-background p-3">
          <p className="text-sm text-muted-foreground">{t("articles.page.attachments.nameHint")}</p>
          {pending.map((item) => (
            <div key={item.id} className="flex min-w-0 flex-wrap items-center gap-2 sm:flex-nowrap">
              <Input
                className="basis-full sm:basis-auto"
                value={item.name}
                maxLength={NAME_MAX_LENGTH}
                placeholder={t("articles.page.attachments.noName")}
                aria-label={t("articles.page.attachments.nameOf", { name: item.file.name })}
                onChange={(event) => changePending(item.id, { name: event.target.value })}
              />
              <KindSelect value={item.kind} aria-label={t("articles.page.attachments.kindOf", { name: item.file.name })} onChange={(event) => changePending(item.id, { kind: event.target.value as AttachmentKind })} />
              <Button type="button" variant="ghost" size="icon-sm" disabled={busy} aria-label={t("articles.page.attachments.dismiss", { name: item.file.name })} onClick={() => setPending((current) => current.filter(({ id }) => id !== item.id))}><X /></Button>
            </div>
          ))}
          <Button type="submit" size="sm" className="justify-self-start" disabled={busy}><Upload />{t("articles.page.attachments.upload")}</Button>
        </form>
      )}
      {attachments?.length === 0 && pending.length === 0 && <p className="text-sm text-muted-foreground">{t("articles.page.attachments.empty")}</p>}
      {groups.map(({ kind, items }) => (
        <div key={kind} className="grid gap-2">
          {groups.length > 1 && <h3 className="text-xs font-medium text-muted-foreground">{t(`articles.page.attachments.kinds.${kind}`)}</h3>}
          <ul className="grid gap-2" aria-label={t(`articles.page.attachments.kinds.${kind}`)}>
            {items.map((attachment) => {
              const name = attachmentLabel(attachment)
              const details = [
                attachment.link ? (URL.canParse(attachment.link) && new URL(attachment.link).hostname) : attachment.name && attachment.extension.toUpperCase(),
                attachment.size !== null && `${(attachment.size / 1024).toFixed(0)} KB`,
              ].filter(Boolean).join(" · ")
              const Icon = attachment.link ? Link2 : FileText
              return (
                <li key={attachment.id} className="flex min-w-0 items-center gap-1 rounded-lg border bg-background p-3">
                  {attachment.is_image ? (
                    <button type="button" className="-my-1.5 mr-1 size-8 shrink-0 overflow-hidden rounded-md border focus-visible:ring-3 focus-visible:ring-ring/50" onClick={() => setOpenImage(images.indexOf(attachment))} aria-label={t("photoViewer.open", { name })}>
                      <img src={getMediaUrl(attachment.url) ?? undefined} alt="" loading="lazy" className="size-full object-cover" />
                    </button>
                  ) : <Icon className="mr-2 size-5 shrink-0 text-muted-foreground" />}
                  {canEdit && editing === attachment.id ? (
                    <AttachmentForm attachment={attachment} label={name} busy={busy} onSave={(value, nextKind) => change(attachment, value, nextKind)} onCancel={() => setEditing(null)} />
                  ) : (
                    <>
                      <span className="min-w-0 flex-1 truncate text-sm">{name}<span className="ml-2 text-xs text-muted-foreground">{details}</span></span>
                      {canEdit && <button type="button" className="rounded-md p-2 text-muted-foreground hover:bg-muted hover:text-foreground" onClick={() => setEditing(attachment.id)} aria-label={t("articles.page.attachments.edit", { name })}><Pencil className="size-4" /></button>}
                      {attachment.link ? (
                        <a className="rounded-md p-2 text-muted-foreground hover:bg-muted hover:text-foreground" href={attachment.link} target="_blank" rel="noopener noreferrer" aria-label={t("articles.page.attachments.openLink", { name })}><ExternalLink className="size-4" /></a>
                      ) : (
                        <a className="rounded-md p-2 text-muted-foreground hover:bg-muted hover:text-foreground" href={getMediaUrl(attachment.url) ?? undefined} download aria-label={t("articles.page.attachments.download", { name })}><Download className="size-4" /></a>
                      )}
                      {canEdit && <button type="button" className="rounded-md p-2 text-muted-foreground hover:bg-destructive/10 hover:text-destructive" disabled={busy} onClick={() => void remove(attachment)} aria-label={t("articles.page.attachments.remove", { name })}><Trash2 className="size-4" /></button>}
                    </>
                  )}
                </li>
              )
            })}
          </ul>
        </div>
      ))}
      <PhotoViewer photos={images.map((image) => ({ src: getMediaUrl(image.url) ?? "", alt: attachmentLabel(image) }))} index={openImage} onIndexChange={setOpenImage} />
    </section>
  )
}

function KindSelect(props: ComponentProps<"select">) {
  const { t } = useTranslation()
  return (
    <select {...props} className="h-8 min-w-28 rounded-lg border border-input bg-background px-2 text-sm font-normal">
      {ATTACHMENT_KINDS.map((kind) => <option key={kind} value={kind}>{t(`articles.page.attachments.kinds.${kind}`)}</option>)}
    </select>
  )
}

function AttachmentForm({ attachment, label, busy, onSave, onCancel }: {
  attachment: ArticleAttachment
  label: string
  busy: boolean
  onSave: (name: string, kind: AttachmentKind) => void
  onCancel: () => void
}) {
  const { t } = useTranslation()
  const [name, setName] = useState(attachment.name)
  const [kind, setKind] = useState(attachment.kind)
  return (
    <form
      className="flex min-w-0 flex-1 flex-wrap items-center gap-1 sm:flex-nowrap"
      onSubmit={(event) => { event.preventDefault(); onSave(name, kind) }}
      onKeyDown={(event) => { if (event.key === "Escape") onCancel() }}
    >
      <Input autoFocus className="basis-full sm:basis-auto" value={name} required={attachment.link !== ""} maxLength={NAME_MAX_LENGTH} aria-label={t("articles.page.attachments.nameOf", { name: label })} onChange={(event) => setName(event.target.value)} />
      <KindSelect value={kind} aria-label={t("articles.page.attachments.kindOf", { name: label })} onChange={(event) => setKind(event.target.value as AttachmentKind)} />
      <Button type="submit" variant="ghost" size="icon-sm" disabled={busy} aria-label={t("save")}><Check /></Button>
      <Button type="button" variant="ghost" size="icon-sm" disabled={busy} aria-label={t("actions.cancel")} onClick={onCancel}><X /></Button>
    </form>
  )
}
