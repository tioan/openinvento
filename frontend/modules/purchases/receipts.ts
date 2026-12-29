import { purchasesApi } from "./api"

export type ReceiptDraft = { files: File[]; link: string }
export const noReceipt: ReceiptDraft = { files: [], link: "" }

export const hasReceipt = ({ files, link }: ReceiptDraft) => files.length > 0 || link.trim() !== ""

/** Saves one after the other. Returns what is left when one fails, so it can be tried again without saving any twice. */
export async function saveReceipts(purchase: string, receipt: ReceiptDraft): Promise<{ left: ReceiptDraft; error: unknown }> {
  let left = receipt
  try {
    for (const file of receipt.files) {
      await purchasesApi.addReceipt(purchase, file)
      left = { ...left, files: left.files.slice(1) }
    }
    if (left.link.trim()) await purchasesApi.addReceipt(purchase, left.link.trim())
    return { left: noReceipt, error: null }
  } catch (error) {
    return { left, error }
  }
}
