# Identical entries on public collections

Status: draft, 2026-12-27.

A collection with several pieces of the same thing, each as its own entry with
its own identifier, shows look-alike cards on its public page. With this, they
appear once, with the number of pieces and a list of each one.

Builds on public collections with rooms and a table view
(`public-rooms-and-table.md`). Only the display changes: entries stay separate,
and nothing is merged.

## 1. The switch

The owner switches "Show identical entries together" for each collection.

- Off at first: an update makes nothing new public.
- Switching it on makes identifiers and quantities public (see 3), so it needs
  the role to publish. Switching it off needs the role to edit.
- Whoever takes a collection over switches it on again.

## 2. What is identical

Entries on the public page with the same

- type (article or box),
- name, ignoring case and superfluous spaces,
- manufacturer (the field `manufacturer`), in the same way,
- category,
- and, while visitors can ask to borrow, the same answer to "can it be asked
  for": entries that are not lendable make a group of their own.

Manufacturer and category count whether the owner released them or not. Kits are
never grouped. Hidden entries aren't on the page and don't count.

## 3. API

`GET /api/collections/public/<token>/` has three more values on every entry. All
are `null` while the switch is off.

| Field | Value while on |
| --- | --- |
| `group` | the same opaque string for identical entries; `null` without a twin |
| `identifier` | the identifier; only for entries with a `group` |
| `quantity` | the pieces of the entry |

For the owner:

- `PATCH /api/collections/<uuid>/public/view/` accepts `group_identical`.
- The collection's detail answer has `group_identical`.

The server decides what is identical, because it knows manufacturers and
categories that visitors don't. The browser puts the entries together.

## 4. The page

A **piece** is one entry of a group.

The title of a card or group says how many pieces there are, "Spotlight ·
3 pieces": the sum of the quantities of the entries shown. One piece isn't
counted. An entry without a twin but with a quantity above 1 says so too.

A list of the pieces shows, per entry, the identifier, the room, the status, the
number of pieces if above 1, what is for sale, and the request button. Requests
stay for one entry; the request form names the identifier so that two identical
ones can be told apart.

- **Cards:** a group is one card with the photos of its pieces.
- **Table:** a row with the name and number, then one row per piece, with the
  identifier in the name column. Sorting moves a group as a whole to where its
  first piece would be.
- **Phones:** one item of the compact list with the pieces below the name.

Without a chosen order, the pieces are listed room by room, then by identifier.

Search, room buttons, filters and their counts look at single entries, as
before. A group lists only the pieces that fit, and counts those. The search also
finds an identifier.

## 5. Other requirements

- **API first:** the page only uses the answer above.
- **Queries:** a fixed number more, however many entries there are. None while
  the switch is off.
- **Metrics:** none.
- **Dual stack:** no addresses involved.
- **Languages:** en, de, es, fr.

## 6. Tests

- Backend: `modules/collections/tests/tests_identical.py`.
- Frontend: `frontend/scripts/public-identical.test.js` (`pnpm run identical:test`).
