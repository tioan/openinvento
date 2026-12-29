import { deleteData, fetchData, postData } from "@/utils/api/base"

export type Note = { id: number; entry: string; entry_name: string; entry_type: string; text: string; created_at: string }

// The API of an external module is below /api/external/<name>/.
const PATH = "/api/external/example_notes/notes/"

export const notesApi = {
  list: (entry?: string) => fetchData<Note[]>(entry ? `${PATH}?entry=${entry}` : PATH),
  create: (entry: string, text: string) => postData<Note>(PATH, { entry, text }),
  delete: (id: number) => deleteData<void>(`${PATH}${id}/`),
}
