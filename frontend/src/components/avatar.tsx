import { useState } from "react"
import { UserRound } from "lucide-react"
import { cn } from "cn"

import { getMediaUrl } from "@/utils/api/base"
import { colorOf, initials } from "@/utils/profile-image"

type AvatarProps = {
  /** null for somebody nobody knows, for example a deleted account. */
  name: string | null
  image: string | null | undefined
  className?: string
}

/** The picture of a user, or their initials. Only decoration: the name stands next to it. */
export function Avatar({ name, image, className }: AvatarProps) {
  const [failed, setFailed] = useState<string | null>(null)
  const src = getMediaUrl(image)
  const letters = name ? initials(name) : ""
  const shape = cn("inline-flex size-6 shrink-0 items-center justify-center overflow-hidden rounded-full text-[0.625rem] leading-none font-medium select-none", className)

  if (src && src !== failed) {
    return <img src={src} alt="" data-slot="avatar" className={cn(shape, "object-cover")} onError={() => setFailed(src)} />
  }
  return (
    <span aria-hidden="true" data-slot="avatar" className={cn(shape, name && letters ? colorOf(name) : "bg-muted text-muted-foreground")}>
      {letters || <UserRound className="size-3/5" />}
    </span>
  )
}
