/** Opens the user's own mail program with a prepared answer; OpenInvento sends nothing. Empty paragraphs are left out. */
export function mailLink(email: string, subject: string, paragraphs: string[]) {
  const body = paragraphs.filter(Boolean).join("\n\n").replaceAll("\n", "\r\n")
  return `mailto:${encodeURIComponent(email).replace("%40", "@")}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`
}
