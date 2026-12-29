export type Contact = { name: string; email: string; contact: string; message: string }

export const EMPTY_CONTACT: Contact = { name: "", email: "", contact: "", message: "" }

/** What the backend takes, from the form with the fields below. */
export function contactInput(form: HTMLFormElement, { name, email, contact, message }: Contact) {
  return {
    name: name.trim(), email: email.trim(), contact: contact.trim(), message: message.trim(),
    homepage: String(new FormData(form).get("homepage") ?? ""),
  }
}
