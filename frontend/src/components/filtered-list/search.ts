// Below this many items, a search field is more in the way than it helps.
export const SEARCH_FROM = 12

// How many cards or rows are added at once. The photos of a step have to stay below the limit of requests per second in nginx.conf.
export const STEP = 24

const LETTERS: Record<string, string> = { "ß": "ss", "ø": "o", "æ": "ae", "œ": "oe", "ł": "l", "đ": "d" }
const UMLAUTS: Record<string, string> = { "ä": "ae", "ö": "oe", "ü": "ue" }

const withoutMarks = (text: string) => text.normalize("NFD").replace(/\p{Diacritic}/gu, "")

/** The text in small letters, once without marks ("muller") and once with "ae", "oe", "ue" ("mueller"), as on the server. */
function spellings(text: string) {
  const lower = text.toLowerCase().normalize("NFC").replace(/[ßøæœłđ]/g, (letter) => LETTERS[letter])
  return [withoutMarks(lower), withoutMarks(lower.replace(/[äöü]/g, (letter) => UMLAUTS[letter]))]
}

/** Whether every word of the search is somewhere in the texts, no matter in which order. "mojlighet" finds "MÖJLIGHET". */
export function matches(search: string, texts: string[]) {
  const [plain, spelled] = spellings(texts.join("\n"))
  return search.split(/\s+/).every((word) => {
    const [plainWord, spelledWord] = spellings(word)
    return plain.includes(plainWord) || spelled.includes(spelledWord)
  })
}
