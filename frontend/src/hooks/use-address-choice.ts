import { useSearchParams } from "react-router"

/**
 * One of a few that is part of the address, so it is still chosen after a reload and on the way back from another page.
 * The first one needs no name in the address. Choosing replaces the entry in the history, as the lists of the sales page do.
 */
export function useAddressChoice<T extends string | number>(name: string, options: readonly T[], first: T, forget: readonly string[] = []) {
  const [params, setParams] = useSearchParams()
  const wanted = params.get(name)
  const value = options.find((option) => String(option) === wanted) ?? first

  function choose(next: T) {
    setParams((before) => {
      if (next === first) before.delete(name)
      else before.set(name, String(next))
      // What belongs to the choice before, for example the filter of another list.
      for (const other of forget) before.delete(other)
      return before
    }, { replace: true, preventScrollReset: true })
  }

  return [value, choose] as const
}
