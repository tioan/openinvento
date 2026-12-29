import { deleteData, putData } from "./api/base"

/** Sent after the user has changed their own picture. */
export const PROFILE_IMAGE_CHANGED_EVENT = "openinvento:profile-image-changed"

/** Width and height of the stored picture, as in the backend. */
export const PROFILE_IMAGE_SIZE = 320

export async function saveProfileImage(picture: Blob) {
  const body = new FormData()
  body.set("image", picture, "picture.jpg")
  const { image } = await putData<{ image: string }>("/api/me/image/", body)
  window.dispatchEvent(new Event(PROFILE_IMAGE_CHANGED_EVENT))
  return image
}

export async function removeProfileImage() {
  await deleteData<void>("/api/me/image/")
  window.dispatchEvent(new Event(PROFILE_IMAGE_CHANGED_EVENT))
}

/** The first letters of the first and the last word. */
export function initials(name: string) {
  const words = name.split(/[\s._-]+/).map((word) => word.match(/[\p{L}\p{N}]/u)?.[0]).filter(Boolean)
  const letters = words.length > 1 ? [words[0], words.at(-1)] : words
  return letters.join("").toLocaleUpperCase()
}

// Enough contrast for small letters, light and dark.
const COLORS = [
  "bg-red-200 text-red-900 dark:bg-red-900 dark:text-red-100",
  "bg-orange-200 text-orange-900 dark:bg-orange-900 dark:text-orange-100",
  "bg-lime-200 text-lime-900 dark:bg-lime-900 dark:text-lime-100",
  "bg-emerald-200 text-emerald-900 dark:bg-emerald-900 dark:text-emerald-100",
  "bg-cyan-200 text-cyan-900 dark:bg-cyan-900 dark:text-cyan-100",
  "bg-blue-200 text-blue-900 dark:bg-blue-900 dark:text-blue-100",
  "bg-violet-200 text-violet-900 dark:bg-violet-900 dark:text-violet-100",
  "bg-pink-200 text-pink-900 dark:bg-pink-900 dark:text-pink-100",
]

/** Always the same color for the same name. */
export function colorOf(name: string) {
  let hash = 0
  for (const character of name) hash = (hash * 31 + character.codePointAt(0)!) % 1_000_003
  return COLORS[hash % COLORS.length]
}
