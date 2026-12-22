import { useTranslation } from "react-i18next"

import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"

import type { Contact } from "./contact"

/** Who asks for something, in a form for visitors. */
export default function ContactFields({ value, onChange }: { value: Contact; onChange: (change: Partial<Contact>) => void }) {
  const { t } = useTranslation()
  return (
    <>
      <label className="grid gap-1.5">
        {t("visitorRequests.name")}
        <Input name="name" required maxLength={100} autoComplete="name" value={value.name} onChange={(event) => onChange({ name: event.target.value })} />
      </label>
      <label className="grid gap-1.5">
        {t("visitorRequests.email")}
        <Input type="email" name="email" required maxLength={254} autoComplete="email" value={value.email} onChange={(event) => onChange({ email: event.target.value })} />
      </label>
      <label className="grid gap-1.5">
        {t("visitorRequests.contact")}
        <Input name="contact" maxLength={200} value={value.contact} onChange={(event) => onChange({ contact: event.target.value })} />
      </label>
      <label className="grid gap-1.5">
        {t("visitorRequests.message")}
        <Textarea name="message" maxLength={1000} value={value.message} onChange={(event) => onChange({ message: event.target.value })} />
      </label>
      {/* Only bots see and fill in this field. */}
      <input type="text" name="homepage" tabIndex={-1} autoComplete="off" aria-hidden="true" className="hidden" />
    </>
  )
}
