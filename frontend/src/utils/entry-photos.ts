import { photosChange } from "@/utils/entry-changes"

/** Tell other parts of the page, for example cards of modules, that the photos of an entry changed. */
export const announceEntryPhotos = photosChange.announce

/** Calls the listener after each change to the photos of an entry. Returns a function that stops it. */
export const onEntryPhotosChange = photosChange.listen
