import { StickyNoteIcon } from "lucide-react"

import { registerPage, registerSlot } from "@/slots/slot-manager"

import NotesCard from "./NotesCard"
import NotesPage from "./NotesPage"
import "./style.css"

registerSlot("entry-details", "example_notes", NotesCard)
registerPage({
  module: "example_notes",
  path: "example-notes",
  component: NotesPage,
  titleKey: "modules.example_notes.name",
  sidebar: { icon: StickyNoteIcon },
})
