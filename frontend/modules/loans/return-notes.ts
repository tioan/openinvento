import { compressArticleImage } from "@/utils/article-image"

import { loansApi, type ApplicableChecklist, type Loan } from "./api"

// How many photos the backend takes for one loan, see models.py.
export const MAX_PHOTOS = 5

/** A photo that is chosen but not uploaded yet. */
export type NewPhoto = { file: File; url: string }

export type ReturnDraft = { note: string; photos: NewPhoto[] }

/** What was noted on the return of one entry, or of one loan if several are returned. */
export type ReturnNote = Pick<ApplicableChecklist, "entry" | "loan"> & ReturnDraft

export const EMPTY_DRAFT: ReturnDraft = { note: "", photos: [] }

/** Scales the pictures down before they are uploaded. Throws if one isn't a JPEG or PNG. */
export async function readPhotos(files: File[]): Promise<NewPhoto[]> {
  const compressed = await Promise.all(files.map(compressArticleImage))
  return compressed.map((file) => ({ file, url: URL.createObjectURL(file) }))
}

/**
 * Adds the photos to the loans that were just returned. The return itself is done by then, so a photo that
 * can't be stored throws nothing: failed tells it, and it can be added again later.
 */
export async function addPhotos(loans: Loan[], notes: ReturnNote[]): Promise<{ loans: Loan[]; failed: boolean }> {
  let failed = false
  const added = new Map<number, Loan["photos"]>()
  for (const { entry, loan: loanId, photos } of notes) {
    const loan = loans.find((other) => loanId === null ? other.entry === entry : other.id === loanId)
    if (!loan) continue
    for (const { file } of photos) {
      try {
        added.set(loan.id, [...(added.get(loan.id) ?? []), await loansApi.addPhoto(loan.id, file)])
      } catch {
        failed = true
      }
    }
  }
  return { loans: loans.map((loan) => ({ ...loan, photos: [...loan.photos, ...(added.get(loan.id) ?? [])] })), failed }
}
