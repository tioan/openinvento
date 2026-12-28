# Which entry a loan request is for

Status: draft, 2026-12-28.

A request names what it asks for by the name of the entry. Where an inventory
has several entries of the same name, for example three spotlights, nobody can
tell which one is meant. With this, a request also says which entry it is.

Builds on loan requests of public collections and on identical entries
(`public-identical-entries.md`). No new data: an item of a request already
points to its entry, and what is shown is looked up when it is read, so it is
the identifier and the place of today.

## 1. The people who decide

Each item in `GET /api/collections/<uuid>/requests/`, and in the answers to
accept and decline, has two more values:

| Field | Value |
| --- | --- |
| `identifier` | the identifier of the entry |
| `location` | the names of the places around it, the outermost first, as in the entries of the collection |

For a kit, for a deleted entry and for one that has left the inventory of the
collection they are `null` and `[]`.

The list of requests and the dialog that answers one show both next to the
name. The mail that the reply button opens doesn't: it goes to the visitor.

## 2. The visitor

Each item in `GET /api/collections/public-requests/<token>/` has two more
values. The private link shows **only what the public page of the collection
says about the entry right now**:

| Field | Value | Otherwise |
| --- | --- | --- |
| `identifier` | the identifier, while the owner shows identical entries together and this one has a twin on the page | `null` |
| `room` | the released areas around the entry, the outermost first | `[]` |

Both are empty as well while the collection isn't public, for an entry that is
hidden, removed or deleted, and for a kit. Switching off grouping, hiding the
entry or taking back a room takes effect at once, also on requests made before.

The page behind the private link shows both next to the name.

## 3. Requirements

- **API first:** the pages only use the answers above.
- **Queries:** a fixed number more, however many entries, items or requests
  there are.
- **Languages:** no new texts.
- **Not part of this:** notifications and mails still name the entry only.

## 4. Tests

Backend: `modules/collections/tests/tests_request_entries.py`.
