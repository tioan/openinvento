# Backend modules

Modules are optional Django apps stored as packages in this directory. Instance
administrators can enable or disable available modules under Instance Settings.
`OPENINVENTO_MODULES` provides the initial enabled-module list when the instance
settings row is first created. It defaults to `ai_assistant,mcp`; set it to a
comma-separated list such as `OPENINVENTO_MODULES=loans` to choose another
initial set. Each module also owns its upgrade migration and enables itself for
existing instances when first installed; administrators can change that later
in Instance Settings.

Each module must provide a `module.json` and one `AppConfig` subclass in
`apps.py`.

## Manifest

`module.json` sits next to `apps.py`. It says what the module is called, what
it does and which extension points it uses. The instance settings show this
before an administrator enables the module, and it can be read and checked
without running the module's code:

```json
{
  "name": "Public page",
  "description": "Shows a contact page to people who scan a label without signing in.",
  "uses": ["entry-card", "public-page"]
}
```

- `name` (required) and `description` are English. The frontend shows the
  translations from its locale files, `modules.<module-name>.name` and
  `modules.<module-name>.description`, and falls back to these texts.
- `uses` lists the extension points: `entry-card` (a card in the
  `entry-details` slot), `dashboard-card` (a card in the `dashboard` slot),
  `page` (its own page with a sidebar entry),
  `setting-page` (a per-inventory settings page), and `public-page` (pages or
  API endpoints for people who aren't signed in). The
  instance settings show a fixed sentence for each, and enabling a module with
  `public-page` asks for confirmation.

The manifest is read strictly: a missing file, unknown keys, unknown `uses`
values or a missing `name` stop the start with a message that names the module
and the problem.

Two checks keep `uses` honest. `<Slot>` only shows a module's components if its
manifest lists the slot's value (`entry-card` for `entry-details`,
`dashboard-card` for `dashboard`). And a
Django system check (`modules.E001`) fails if a module's API has a view that
may be opened without signing in while its manifest doesn't list
`public-page`. A view passes if its `permission_classes` include one of DRF's
`IsAuthenticated`, `IsAdminUser`, `DjangoModelPermissions` or
`DjangoObjectPermissions` (the classes themselves, not subclasses; a module's
own permission class goes next to one of them). Views that override
`get_permissions()` and plain Django views count as anonymous, because the
check can't follow them.

Views that may be opened without signing in must not send stored photos as they
are, because a photo can hold the coordinates of where it was taken. For the
photo of an entry, use `public_entry_image_response()` from
`inventory/public_images.py`. It sends the stored file if that was cleaned when
it was added, otherwise a copy without metadata. `public_image_response()`
always sends a copy, for any other picture.

An article can have further photos (`EntryPhoto`, `entry.photos`). They are
always clean, and `public_photo_response()` sends one if members have made it
public (`is_public`), otherwise a 404. Both responses take `small=True` for the
version with 480 pixels, for lists and cards.

Names of categories, tags and manufacturers can be internal. A public page that
visitors can filter by them uses `modules/public_filters.py`, in which the owner
releases each one, and the components in `src/components/filtered-list`: search,
filters, their settings, the photos of a card, and long lists in steps.

## Django app

Each enabled module must provide one `AppConfig` subclass in `apps.py`.
Django then loads its models, migrations, admin registrations, and `ready()`
hooks as it would for any other installed app. A module may provide a
`urls.py`; when present, its routes are included below `/api/<module-name>/`.
Set `url_prefix` or `urlconf` on the app config to customize those defaults.

Apply module migrations with `python manage.py migrate` after installing a new
module. Disabling a module hides its frontend and API routes; its database
tables and data are retained.

## Availability of entries

A module can show whether an entry is available or lent out without importing
the module that knows, so it also works while that module is disabled:

```python
from modules.availability import get_availability

availability = get_availability(entries)  # InventoryEntry objects
availability.get(entry.pk)  # "available", "lent_out", "unavailable" or None
```

An entry is `lent_out` once all its pieces are: an article with quantity 10 of
which one is lent out is still `available`. A box is one piece. It is
`unavailable` if no piece can be lent out although not all of them are out,
because some came back with a problem that isn't resolved yet or are held for a
buyer.

Entries without a status are missing from the result: their type can't be lent,
or the loans module is disabled. Ask once for a whole list, the number of
queries doesn't depend on its length. The function doesn't check access, so
only pass entries the caller may show. It never tells who has an entry, since
when or until when.

Loans answers through `register_availability_provider()`, called in the
`ready()` of its app config. Only one module can do that.

## Lending out entries

A module can reserve an entry without importing the module that lends, so it
also works while that module is disabled:

```python
from modules import lending

if lending.can_book():
    lending.free_pieces(entry, starts_on, ends_on)  # pieces free on every day
    lending.busy_periods(entry, starts_on, ends_on)  # [(first day, last day)]
    reference = lending.book(entry, user, starts_on, ends_on, quantity=2)
    lending.booking_states([reference])  # {reference: "reserved"}
```

`book()` raises the API error `entry_not_available` if there aren't enough free
pieces. Keep the reference: `booking_states()` tells later whether the booking
is `reserved`, `lent`, `returned`, `cancelled`, `expired` or `gone`. Access
isn't checked, and the answers tell until when something is lent out, so think
about who may see them.

`book_several(user, lines)` books several `BookingLine`s, each with its own
period, or none of them: then the error `entries_not_available` names every line
that is missing. `unavailable_lines(lines)` finds these without booking anything.

`kits(inventory=...)` lists what can only be booked as a whole. In a `KitLine`, a
kit goes into `book_several()` and `unavailable_lines()` next to single entries,
and has one reference. `kit_busy_periods()` is `busy_periods()` for a kit.

Loans answers through `register_lending_provider()`, called in the `ready()` of
its app config. Only one module can do that.

`unreserved_pieces(entry)` tells how many pieces can be given away for good
without taking any from a reservation.

## Pieces held for buyers

A module that hands entries out asks how many pieces are held for buyers:

```python
from modules.holds import held_for_buyers

held_for_buyers([entry.pk])  # {entry.pk: 2}, empty if nothing is held
```

Sales answers through `register_holds_provider()`, and only while it is enabled.
Loans counts these pieces as taken from today on without an end.

## Columns in the export

A module can add columns to `entries.csv` in the export of an inventory:

```python
from modules.export_columns import register_export_columns

register_export_columns("<module-name>", ("weight",), weights)
```

`weights(user, inventory)` returns `{entry.pk: {"weight": 2}}`, or `None` if this
user may not have the columns. Every member can export an inventory, so check the
access there. An export with an API key has no columns of modules.

## Metrics

A module can add its own numbers to `/api/metrics/`:

```python
from modules.more_metrics import Gauge, register_metrics

register_metrics("<module-name>", my_gauges)  # my_gauges(user) returns a list of Gauge
```

Return only what the user may see. The module `metrics` shows instance
administrators the counts of every inventory, so decide whether being one is
enough for your numbers.

## Daily jobs

A module can run a job once a day. It registers the job in the `ready()` of its
app config:

```python
from modules.daily_jobs import register_module_daily_job

register_module_daily_job("<module-name>: delete old data", delete_old_data)
```

The job runs in the scheduler process at midnight server time, or at the time
passed as `run_at`. After a start it runs once right away if that time has
passed, so it must do no harm when it runs twice a day. It also runs while the
module is disabled, because the module's data is kept.

## Filters for the search

A module can add a filter to the search over entries. Describe it with an `EntryFilter` from `modules/entry_filters.py`
and register it in `ready()` of the `AppConfig`:

```python
def ready(self):
    from modules.entry_filters import register_entry_filter

    from .entry_filter import loan_filter

    register_entry_filter("loans", loan_filter)
```

The filter is only there while the module is enabled. The search calls `find()` only with a value that `choices()`
returned for the user. Neither may tell something that the user can't see elsewhere. The frontend takes its texts from
`search.moduleFilters.<name>` in the locale files. `modules/loans/entry_filter.py` is an example.

## Frontend

A module's frontend lives in `frontend/modules/<module-name>/`. To show a
component in a core page, register it for a slot in the module's `index.ts`,
which the frontend loads at startup:

```ts
import { registerSlot } from "@/slots/slot-manager"
import MyCard from "./MyCard"

registerSlot("entry-details", "<module-name>", MyCard)
```

`<Slot>` renders the registered components only while the module is enabled
and lists the slot's `uses` value in its `module.json`.
The available slots and the props they pass are listed in
`frontend/src/slots/slot-manager.ts`; `entry-details` is shown on the article,
box and area pages and in the shelf edit dialog, `dashboard` on the dashboard
for the selected inventory.

A module can also have pages of its own. Register them in the same
`index.ts`; each page gets a route below `/app/<path>` and, with `sidebar`,
an entry in the main sidebar menu after the areas entry:

```ts
import { BoxesIcon } from "lucide-react"
import { registerPage } from "@/slots/slot-manager"
import MyPage from "./MyPage"

registerPage({
  module: "<module-name>",
  path: "<module-name>",
  component: MyPage,
  titleKey: "modules.<module-name>.name",
  sidebar: { icon: BoxesIcon },
})
```

The route and the sidebar entry only work while the module is enabled and
lists `page` in its `module.json`; otherwise the route sends the user to the
dashboard. A module page can't take over the path of a core page. `titleKey`
is a translation key for the page title in the header and the sidebar label,
so both follow the current language.

A module can register a per-inventory settings page with `registerSettingPage`.
Inventory settings renders it while the module is enabled and lists
`setting-page` in its manifest:

```ts
registerSettingPage({
  module: "<module-name>",
  path: "<module-name>",
  component: MySettingsPage,
  titleKey: "modules.<module-name>.name",
  descriptionKey: "modules.<module-name>.description",
  icon: SettingsIcon,
})
```

The component receives the active `inventoryUuid` and can use a module-owned
settings API and model for its configuration.

A page for people who aren't signed in is registered with
`registerPublicPage({ module, path, component })` and opens at
`/public/<module-name>/<path>`, outside the app layout. As with the scan
handler below, the component asks the module's public API, and the module lists
`public-page`.

The scan routes `/i/<code>` and `/i/<inventory>/<identifier>` are core routes,
since their URLs are printed on labels. One module can handle them before the
login with `registerScanHandler("<module-name>", MyScanRoute)`, as publicpage
does to show its public page to visitors who aren't signed in. When it doesn't
handle a scan, the component renders `<SessionGuard mode="protected" />`, so the
scan goes on to the entry or the login. Visitors aren't signed in, so the
frontend can't tell whether the module is enabled: the handler asks the
module's public API, which answers 404 while the module is disabled. Such a
module lists `public-page`, which the system check enforces for that API.
