/** A code counts again after it was out of the picture for this long. */
export const REPEAT_AFTER_MS = 1500

/**
 * Decides which codes count while the camera keeps looking. The camera reads a label many times a second and
 * sometimes misses it for a moment, so the same code only counts again after it was gone for a while. A different
 * code counts at once.
 */
export function createCodeFilter(repeatAfter = REPEAT_AFTER_MS) {
  const lastSeen = new Map<string, number>()
  let latest: string | null = null
  return {
    /** Takes the codes of one picture, the most likely one first. Returns that one if it counts, otherwise null. */
    accept(codes: string[], now: number): string | null {
      const [candidate] = codes
      const seen = candidate === undefined ? undefined : lastSeen.get(candidate)
      const counts = candidate !== undefined && (seen === undefined || now - seen > repeatAfter)
      // Others in the picture that counted before are still there. New ones wait until they are the first.
      for (const code of codes) if (lastSeen.has(code)) lastSeen.set(code, now)
      if (!counts) return null
      lastSeen.set(candidate, now)
      latest = candidate
      return candidate
    },
    /** Call it after a pause in which no picture was read: the last code may still be in front of the camera. */
    resume(now: number) {
      if (latest !== null) lastSeen.set(latest, now)
    },
    /** Lets all codes count again, for a retry. */
    forget() {
      lastSeen.clear()
      latest = null
    },
  }
}

type Box = { x: number; y: number; width: number; height: number }

/** The values of the codes in a picture, the one closest to its middle first. */
export function codesFromMiddle(codes: { rawValue: string; boundingBox: Box }[], width: number, height: number) {
  const distance = ({ boundingBox: box }: { boundingBox: Box }) =>
    Math.hypot(box.x + box.width / 2 - width / 2, box.y + box.height / 2 - height / 2)
  return [...codes].sort((a, b) => distance(a) - distance(b)).map((code) => code.rawValue)
}
