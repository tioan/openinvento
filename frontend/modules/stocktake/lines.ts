import type { Line, LinesAnswer } from "./api"

/** The lines after an answer of the server, which can leave out those that didn't change. */
export function mergeLines(current: Line[], answer: LinesAnswer): Line[] {
  if (answer.full) return answer.lines
  const sent = new Map(answer.lines.map((line) => [line.id, line]))
  const unexpected = new Set(answer.unexpected)
  const kept = current
    // A tick that was taken back removes the line of something that wasn't on the list.
    .filter((line) => line.expected || unexpected.has(line.id))
    .map((line) => sent.get(line.id) ?? (line.found_at ? line : { ...line, state: answer.states[line.id] ?? "open" }))
  const known = new Set(kept.map((line) => line.id))
  return [...kept, ...answer.lines.filter((line) => !known.has(line.id))]
}

/** Puts changed lines into the list, and takes one out that doesn't exist any more. */
export function replaceLines(current: Line[], changed: Line[], removed?: string): Line[] {
  const byId = new Map(changed.map((line) => [line.id, line]))
  const kept = current.filter((line) => line.entry !== removed).map((line) => byId.get(line.id) ?? line)
  const known = new Set(kept.map((line) => line.id))
  return [...kept, ...changed.filter((line) => !known.has(line.id))]
}

export const isOpen = (line: Line) => line.state === "open" || line.state === "missing"
const isElsewhere = (line: Line) => line.found_at !== null && (line.elsewhere || !line.expected)

export const FILTERS = {
  open: isOpen,
  found: (line: Line) => line.found_at !== null,
  elsewhere: isElsewhere,
  lost: (line: Line) => line.lost !== null,
  uncounted: (line: Line) => line.found_at !== null && Boolean(line.now?.ask) && line.count === null,
  all: () => true,
}
export type Filter = keyof typeof FILTERS

/** Where it is now, or after the end, where it was at the start. */
const placeOf = (line: Line) => line.now ?? { parent: line.expected_in, path: line.expected_path }

export type Group = { place: string | null; path: string[]; lines: Line[] }

/** The lines by the place they are directly in. What is at `here` comes first, what is in no place last. */
export function groupLines(lines: Line[], here: string | null): Group[] {
  const groups = new Map<string, Group>()
  for (const line of lines) {
    const { parent, path } = placeOf(line)
    const key = parent ?? ""
    const group = groups.get(key) ?? { place: parent, path, lines: [] }
    group.lines.push(line)
    groups.set(key, group)
  }
  const rank = (group: Group) => group.place === null ? 2 : group.place === here ? 0 : 1
  const compare = (a: string, b: string) => a.localeCompare(b, undefined, { numeric: true })
  for (const group of groups.values()) group.lines.sort((a, b) => compare(a.name, b.name))
  return [...groups.values()].sort((a, b) => rank(a) - rank(b) || compare(a.path.join("\n"), b.path.join("\n")))
}

/** What nobody has found yet in a box, at any level, together with the box itself. */
export function openInBox(box: string, lines: Line[]): Line[] {
  const inside = new Set([box])
  // Again until nothing is added: an inner box can come before the outer one.
  for (let before = 0; before !== inside.size;) {
    before = inside.size
    for (const line of lines) if (line.type === "box" && inside.has(placeOf(line).parent ?? "")) inside.add(line.entry)
  }
  return lines.filter((line) => isOpen(line) && (line.entry === box || inside.has(placeOf(line).parent ?? "")))
}
