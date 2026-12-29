import { useRef, useState, type ChangeEvent } from "react"
import { useTranslation } from "react-i18next"
import { ImagePlus, X } from "lucide-react"

import { Avatar } from "@/components/avatar"
import { askConfirm } from "@/components/confirm/confirm"
import { CropDialog } from "@/components/settings/crop-dialog"
import { Button } from "@/components/ui/button"
import { FieldError } from "@/components/ui/field"
import { removeProfileImage, saveProfileImage } from "@/utils/profile-image"

type Props = {
  name: string
  image: string | null
  onChange: (image: string | null) => void
}

/** The user's own picture. It is stored at once, without the form below it. */
export function ProfileImageSettings({ name, image, onChange }: Props) {
  const { t } = useTranslation()
  const input = useRef<HTMLInputElement>(null)
  const [picture, setPicture] = useState<ImageBitmap | null>(null)
  const [removing, setRemoving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function choose(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    // The same file can be chosen again.
    event.target.value = ""
    if (!file) return
    setError(null)
    if (!["image/jpeg", "image/png"].includes(file.type)) {
      setError(t("imageUpload.formatError"))
      return
    }
    try {
      setPicture(await createImageBitmap(file))
    } catch {
      setError(t("imageUpload.processError"))
    }
  }

  function closeCrop() {
    setPicture(null)
    picture?.close()
  }

  async function remove() {
    if (!await askConfirm({
      title: t("settings.picture.removeQuestion.title"),
      text: t("settings.picture.removeQuestion.text"),
      action: t("settings.picture.remove"),
      destructive: true,
    })) return
    setRemoving(true)
    setError(null)
    try {
      await removeProfileImage()
      onChange(null)
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : t("settings.picture.removeError"))
    } finally {
      setRemoving(false)
    }
  }

  return (
    <div className="mt-8 grid gap-2">
      <div className="flex items-center gap-4">
        <Avatar name={name} image={image} className="size-20 text-2xl" />
        <div className="grid gap-2">
          <p className="text-sm font-medium">{t("settings.picture.title")}</p>
          <div className="flex flex-wrap gap-2">
            <Button type="button" variant="outline" size="sm" onClick={() => input.current?.click()}>
              <ImagePlus />{t(image ? "settings.picture.replace" : "settings.picture.choose")}
            </Button>
            {image && (
              <Button type="button" variant="ghost" size="sm" disabled={removing} onClick={() => void remove()}>
                <X />{t("settings.picture.remove")}
              </Button>
            )}
          </div>
        </div>
      </div>
      <p className="text-sm text-muted-foreground">{t("settings.picture.description")}</p>
      <FieldError>{error}</FieldError>
      <input ref={input} type="file" accept="image/jpeg,image/png" aria-label={t("settings.picture.choose")} className="hidden" onChange={(event) => void choose(event)} />
      {picture && (
        <CropDialog
          picture={picture}
          onClose={closeCrop}
          onUse={async (cropped) => {
            onChange(await saveProfileImage(cropped))
            closeCrop()
          }}
        />
      )}
    </div>
  )
}
