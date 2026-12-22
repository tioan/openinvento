// Below this many offers, a search field is more in the way than it helps.
export const SEARCH_FROM = 12

// How many cards or rows are added at once. The photos of a step have to stay below the limit of requests per second in nginx.conf.
export const STEP = 24

const simplify = (text: string) => text.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase()

/** Whether every word of the search is somewhere in the texts, no matter in which order. "mojlighet" finds "MÖJLIGHET". */
export function matches(search: string, texts: string[]) {
  const text = simplify(texts.join("\n"))
  return simplify(search).split(/\s+/).every((word) => text.includes(word))
}
