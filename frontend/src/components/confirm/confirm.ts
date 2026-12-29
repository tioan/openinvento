/** What the confirm dialog of the app asks. The dialog itself is ConfirmDialogHost.tsx, once on every page. */
export type ConfirmQuestion = {
  /** Asks in a few words, without the name of the thing: "Delete kit?" */
  title: string
  /** Names the thing and says what happens. Several strings are several paragraphs. */
  text?: string | string[]
  /** A list below the text, for example what is still lent out. */
  items?: string[]
  /** One more sentence below the list. */
  note?: string
  /** The button that goes ahead. It repeats the verb of the button that opened the question: "Delete". */
  action: string
  /** The action deletes something or can't be undone: the button is red. */
  destructive?: boolean
  /** Instead of "Cancel". */
  cancel?: string
}

export type PendingQuestion = { id: number; question: ConfirmQuestion }

type Waiting = PendingQuestion & { settle: (confirmed: boolean) => void }

// Questions are answered one after the other, in the order they were asked.
const waiting: Waiting[] = []
const listeners = new Set<() => void>()
let lastId = 0

function changed() {
  listeners.forEach((listener) => listener())
}

/** The browser's own question, for a page without the dialog. */
function askBrowser({ title, text = [], items = [], note }: ConfirmQuestion) {
  const lines = [title, ...[text].flat(), ...items.map((item) => `- ${item}`), ...(note ? [note] : [])]
  return window.confirm(lines.join("\n"))
}

/**
 * Asks the user before something that deletes, replaces or can't be undone, in place of `window.confirm`.
 * Resolves to whether the user went ahead: `if (!await askConfirm({ ... })) return`.
 */
export function askConfirm(question: ConfirmQuestion): Promise<boolean> {
  // Nothing would ever answer, so the browser asks.
  if (listeners.size === 0) return Promise.resolve(askBrowser(question))
  return new Promise((resolve) => {
    waiting.push({ id: ++lastId, question, settle: resolve })
    changed()
  })
}

/** For the dialog: called whenever the question to show changes. Returns how to stop that. */
export function subscribeToQuestions(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
    // Without a dialog nobody can answer what is still open.
    if (listeners.size === 0) waiting.splice(0).forEach(({ settle }) => settle(false))
  }
}

/** For the dialog: the question to show now. */
export function currentQuestion(): PendingQuestion | null {
  return waiting[0] ?? null
}

/** For the dialog: the user's answer to the question with this id. An answer to any other one is ignored. */
export function answerQuestion(id: number, confirmed: boolean) {
  if (waiting[0]?.id !== id) return
  waiting.shift()?.settle(confirmed)
  changed()
}
