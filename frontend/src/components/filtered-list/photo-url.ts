import { getApiUrl } from "@/utils/api/base"

/** The address of a public photo. keep: the browser may use it again without asking the server. */
export function photoUrl(path: string, { small = false, keep = false } = {}) {
  // The address of an image already has a query with its version.
  const [address, version] = path.split("?")
  const query = new URLSearchParams(version)
  if (small) query.set("small", "1")
  if (keep) query.set("keep", "1")
  return getApiUrl(query.size > 0 ? `${address}?${query}` : address)
}
