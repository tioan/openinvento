# Rooms and table view on public pages

Status: draft, 2026-12-27.

Long public lists without photos are hard to scan. Two things help: visitors can
narrow a list down to rooms, and a public collection can be shown as a table.

A **room** is an entry of type `area`. The app calls it "area" everywhere the
owner deals with it; visitors read "room".

Builds on public collections with filters (`modules/public_filters.py`) and on
areas inside areas. With flat areas everything works too, there is just no tree.

| Part | Public collection | Public sales page |
| --- | --- | --- |
| Releasing areas, room filter | yes | yes |
| Table view, start view | yes | no |

## 1. Releasing areas

The owner releases areas one by one, next to the categories and tags in the
filter settings. The logic is shared by both pages.

- Nothing is released at first, and a new area stays private. Only a ticked area
  is released, never the areas inside it with it, and the hint says so.
- Shift and a click on an area with areas below it ticks all of them, not the
  area itself; if they all are ticked, it takes them back. Elsewhere in a list,
  Shift and a click gives everything since the last click the same state.
- The settings show the areas as a tree. Each has the number of entries (or
  offers) below it, at any depth.
  - A collection lists the areas with something in it, and the released ones, so
    that they can be taken back.
  - The sales page lists all areas of the inventory, like its categories and tags.
- A deleted area disappears from the release. An area that moved to another
  inventory is ignored.
- Only the owner changes the release. Whoever takes a collection over releases
  again. The sales page keeps its release on take-over, as it does for
  categories and tags.

## 2. What visitors learn

The names of released areas that have something on the page, and how they are
nested among each other. Nothing about any other area: no name, no id, not even
that it exists.

An entry is shown in the nearest released area above it. The walk goes up its
parents through articles, boxes, shelves and areas, and skips areas that aren't
released. A part inside a rack is shown in the rack's room.

A released area inside a released one: an entry below both belongs to the inner
one, and the outer one includes it.

The cards of both pages show the room of an entry or offer; a kit shows those of
its articles.

## 3. API

Public answers (`GET /api/collections/public/<token>/`,
`GET /api/sales/public/<token>/`):

```json
{
  "areas": [
    {"id": "3f9c2a7d1b0e4c55", "name": "Building", "parent": null},
    {"id": "a01b77d2c4e9f613", "name": "Workshop", "parent": "3f9c2a7d1b0e4c55"}
  ],
  "entries": [{"area": "a01b77d2c4e9f613"}]
}
```

- `areas`: parents before their children, siblings by name. `[]` if nothing is released.
- `id`: opaque and stable (a keyed hash), never the area's uuid. The same area
  has the same id on every page.
- `parent`: the nearest released area above, or `null`.
- `area` on every entry (collections) or offer (sales): an `id` from `areas`, or `null`.
- A kit has no `area`. Its rooms are those of its articles on the page.
- `start_view` (collections only): `"cards"` or `"table"`.

For the owner:

- The settings gain `public_areas` (uuids) and `choices.areas`
  (`[{uuid, name, parent, count}]`; on the sales page `filter_choices.areas`).
  `parent` is the area directly above, or `null`.
- `PATCH /api/collections/<uuid>/public/filters/` and
  `PATCH /api/sales/inventories/<uuid>/` accept `public_areas`. Anything but an
  area of the same inventory: `400`.
- `PATCH /api/collections/<uuid>/public/view/` with `{"start_view": "table"}`.
  Owner only. The collection's detail answer has `start_view`.

## 4. Room filter (both pages)

- A row of toggle buttons with counts: "All (n)" first, then one per room with
  something on the page, in tree order. Not shown without any room.
- Several rooms can be chosen; an item in any of them is shown. A room includes
  the rooms inside it.
- A button says the room's name. If two rooms have the same name, the names of
  the rooms above are put in front: "Building › Workshop".
- The count is the number of items with that room that fit the search and the
  other filters. "All (n)" counts them regardless of the room. Rooms with none are
  hidden unless chosen.
- Rooms combine with the other filters: an item has to fit all. For a kit, one
  and the same article has to.
- In the address: `room=<name>`, once per room, or `room=<id>` if the name isn't
  unique. Unknown values are ignored.

## 5. Table view (collections)

A "Cards / Table" toggle. The page starts in the owner's `start_view` (cards by
default); visitors can switch. The address has `view=` only for the other one.

### Columns

| Column | Shown |
| --- | --- |
| Name | always |
| Room | if an item has a room |
| Tags | if an item has a released tag |
| Status (available, lent out) | while the loans module is enabled |
| Request button | while visitors can ask; same flow as on the cards |

The table has no photos; the cards have them.

### Sorting

A click on a column heading sorts ascending, the next one descending, the third
one goes back to the order of the cards. The heading has `aria-sort`. Items
without a value are last in both directions, ties are sorted by name. Rooms sort
by their full path, so rooms of one building stay together. In the address:
`sort=name`, `sort=-name`, and the same for `room`, `tags`, `status`.

### Filters

A row below the headings:

- a text field for the name, which replaces the search field of the page and
  looks at names only (also of what is in a kit),
- the rooms, in step with the buttons above,
- the tags (an item needs all chosen ones, like the tag buttons of the cards),
- the status,
- "Reset filters", which clears all filters and keeps view and order.

The manufacturer and type lists stay above the table. The tag buttons of the
cards are replaced by the list in the filter row.

All of it is in the address: `q`, `room`, `tag`, `status=available|lent_out`,
`manufacturer`, `type`. A view only applies what it has a control for: the cards
ignore `status`.

### Kits and offers

- A kit is a row like any other, with what is in it below its name. Its rooms and
  tags are those of its articles on the page, its status the kit's.
- What is for sale (`offer`) is shown below the name: price, reserved, pieces and
  the "Interested" link to the sales page, as on the cards. No column of its own,
  and no sorting by price.

### Phones

Below 768 px, where the app switches to its phone layout, there is no table but a
compact list: name, rooms and tags below it, status and request button. The name
field stays above the list; a "Filter and sort" button opens the rooms, tags and
status filters, a choice of the order and the reset button.

## 6. Other requirements

- **API first:** pages only use the answers above. Filtering and sorting happen in
  the browser; there are no further requests.
- **Queries:** released areas add a fixed number of queries, however many entries
  there are. None while nothing is released.
- **Metrics:** none. There is nothing to operate or alert on, and visitors aren't
  followed.
- **Dual stack:** no addresses involved, all URLs are relative.
- **Languages:** en, de, es, fr.

## 7. Tests

- Backend: `modules/collections/tests/tests_areas.py` and
  `modules/sales/tests/tests_areas.py`: release, what visitors see and don't,
  nesting, owner-only, other inventories, take-over, start view, number of queries.
- Frontend: `frontend/scripts/public-rooms.test.js` (`pnpm run rooms:test`): the
  room tree and labels, filtering and counting, address, sorting, columns.
