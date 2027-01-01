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
  `entry-actions` (buttons in the action bar of an entry),
  `page` (its own page with a sidebar entry),
  `setting-page` (a per-inventory settings page), `user-setting-page` (a page in
  the personal settings), `list-actions` (actions for selected entries),
  `scan-actions` (buttons for a scanned entry), `print-actions` (buttons that
  print labels), `notify` (notifications of its
  own kinds), `outbound` (sends data to other servers), and `public-page` (pages
  or API endpoints for people who aren't signed in). The instance settings show
  a fixed sentence for each, and enabling a module with `public-page` or
  `outbound` asks for confirmation.

- `settings` (optional) lists typed settings, see [Settings](#settings).

- `api` and `requires` are only for modules from outside of this repository, see
  [Version of the module API](#version-of-the-module-api). Those also need a
  `version` and a `license`, see [External modules](#external-modules).

The manifest is read strictly: a missing file, unknown keys, unknown `uses`
values or a missing `name` stop the start with a message that names the module
and the problem.

Two checks keep `uses` honest. `<Slot>` only shows a module's components if its
manifest lists the slot's value (`entry-card` for `entry-details`,
`dashboard-card` for `dashboard`, `scan-actions` for `scan-actions`,
`print-actions` for `print-actions`), and the action bar does the same with
`entry-actions`. And a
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

An entry can have further photos (`EntryPhoto`, `entry.photos`). They are
always clean, and `public_photo_response()` sends one if members have made it
public (`is_public`), otherwise a 404. Both responses take `small=True` for the
version with 480 pixels, for lists and cards.

Names of categories, tags and manufacturers can be internal. A public page that
visitors can filter by them uses `modules/public_filters.py`, in which the owner
releases each one, and the components in `src/components/filtered-list`: search,
filters, their settings, the photos of a card, and long lists in steps.

## Version of the module API

What this page describes is the contract between core and modules. Its version is
`API_VERSION` in `modules/contract.py`. Modules in this repository are changed
together with core and don't name it. A module from outside names the version it
was written for, and the later additions it needs:

```json
"api": 2,
"requires": ["some-addition"]
```

A module that doesn't fit isn't loaded, and none of its code runs. The instance
settings show it with the reason, it can't be enabled, and a system check
(`modules.W001`) warns about it. Its data stays in the database.

For changes to core:

- Something is removed, or changed so that existing modules break: raise
  `API_VERSION` and empty `ADDITIONS`.
- Something is added: add a name for it to `ADDITIONS`.

## External modules

A module doesn't have to be in this directory. An administrator can install one
that comes as a ZIP file, without building an image. **It runs with the same
rights as OpenInvento itself**: it can read the whole database and every file.
So what matters is who may bring one in, and nothing in the data directory
decides that:

- A catalog signs the module: its name, its version and the hash of every file.
  The public key is part of the image (`CATALOG_KEYS` in `modules/signing.py`),
  or in `MODULE_CATALOG_KEYS`.
- Or the environment names its hash:
  `EXTERNAL_MODULES_ALLOWED=my_module:sha256:<hash>`, for modules of one's own.

Every process checks this at its start, before it imports anything of the
module, and each file again when it is imported. A module with a changed,
missing or additional file isn't loaded. The instance starts anyway, and the
instance settings show the reason. `EXTERNAL_MODULES=false` switches all of them
off, if one of them stops the start.

```
python manage.py module check my_module-1.0.0.zip      # prints the hash
python manage.py module install my_module-1.0.0.zip
python manage.py module list
python manage.py module remove my_module [--delete-data]
```

Before a module is installed, it is tried in a process of its own, against a
copy of the database: loading, system checks, migrations. If that fails, nothing
changes. An installation, an update or a removal takes effect with the next
start, which also runs the migrations. In the container, the instance settings
have a button for it: `docker/entrypoint.sh` starts everything again without
ending the container. Before those of a new version, a copy of
the database is kept in `DATA_DIRECTORY/modules/backups/`, the last three of
them. An older version can't replace a newer one.
If the migrations fail at that start all the same, the entrypoint starts without
the modules that were just installed, and the instance settings say so.

With `MODULE_CATALOG_URL`, administrators can do all of this in the instance
settings. It names a signed index (`modules/catalog.py`) with the reviewed
versions and those that were withdrawn. The index is only loaded when somebody
opens that page. An older index than the last one is refused. If the catalog
signs an installed version with another key, the new signature replaces the
stored one, as long as the files are the same and the instance trusts the new key.
So a catalog changes its key like this: instances trust both, an administrator
opens the page once, then the old key can go. An installed
version that was withdrawn is marked and the administrators are notified, but it
isn't switched off. Only administrators who are signed in can use this, not an
API key.

The ZIP file holds one folder with the name of the module, built like the ones
here. The differences:

- `module.json` also needs `version` (three numbers, `1.2.0`), `api` and
  `license`. `source` (an https address) is optional.
- Its API is below `/api/external/<module-name>/`, so it can't get in the way of
  addresses that core uses. The app config has the name `modules.<module-name>`
  and sets neither `label` nor `url_prefix`.
- It can only use Python packages that are part of the image.
- No compiled files, no links, at most 1000 files and 20 MB.
- **Foreign keys to models outside of the module use
  `on_delete=models.DB_CASCADE` or `models.DB_SET_NULL`.** The tables stay when
  the module isn't loaded. Django doesn't know them then, and with another rule
  deleting an inventory would fail. Foreign keys inside the module to a model
  with such rows need the same, and a `ManyToManyField` a `through` model. A
  system check (`modules.E003`) enforces this, also for the migrations. Django
  sends no `post_delete` for rows that the database deletes, so a module with
  files of its own removes files without a row in a daily job.

While you develop such a module, link its folder into this directory (and its
frontend into `frontend/modules/`). A module with a `version` follows the rules
for external modules here too, but needs no hash, and `manage.py makemigrations`
and `runserver` work as usual. [`module-sdk/`](../../module-sdk/README.md) has an example
and the tool that builds the ZIP file.

The frontend of an external module is prebuilt: `frontend/index.js`, and
optionally `frontend/style.css` and `frontend/locales/<language>.json`. The page
loads the ones of enabled modules before it shows anything, for at most five
seconds. They import what core provides as usual, but only what
`frontend/src/slots/module-api.ts` lists. That list is part of the module API.

## Django app

Each enabled module must provide one `AppConfig` subclass in `apps.py`.
Django then loads its models, migrations, admin registrations, and `ready()`
hooks as it would for any other installed app. A module may provide a
`urls.py`; when present, its routes are included below `/api/<module-name>/`.
Set `url_prefix` or `urlconf` on the app config to customize those defaults.

Apply module migrations with `python manage.py migrate` after installing a new
module. Disabling a module hides its frontend and API routes; its database
tables and data are retained.

## Roles of the members

Members of an inventory are Viewer, Borrower, Editor or Admin. A view asks for an
action, never for a role: `read`, `borrow`, `edit` or `admin`, and `publish` for
what people without an account can see (`account_auth/roles.py`).

```python
from account_auth.role_views import READ_EDIT, InventoryAccessMixin

class ThingView(InventoryAccessMixin, APIView):
    required_action = READ_EDIT

    def get(self, request, inventory_uuid):
        inventory = self.get_inventory(request, inventory_uuid)
```

The declaration alone refuses nobody: call `get_inventory()`, or look something up in
`get_accessible_inventories()` and pass it to `require_role()`. Without a
declaration a view needs `admin`. Each module has one request for every route in
`tests/role_examples.py`, which is sent with every role. A route that is missing
there fails the tests.

A view that is about no inventory, or that everybody may open without an account,
says why it needs no role: `without_role = "the user's own settings"`. For modules
from outside, a system check (`modules.E005`) fails if a view has neither. It can't
see whether the view asks for the role as well. But until it has done that, nothing it
writes to the database is saved, and an answer without it becomes an error 500 with
the reason in the log. So ask before you write. This doesn't stop a view that declares
`read` and writes: it has to ask for more itself.

In the frontend, `useCan("edit", inventoryUuid)` from `@/hooks/use-can` says whether
to show a button, and `useAccess()` is the same as a function, for lists. The server
refuses in any case. `registerPage()`, `registerSettingPage()`, `registerListAction()`
and `registerEntryAction()` take an `action`: without it, everybody sees a page, only
Admins a page of the settings, and an action for a selection or an entry needs `edit`.

Before an Admin lowers the role of a member or removes them, they see what depends on
that person. A module names such things, and what of them is public, with
`register_member_things()` (`modules/member_things.py`).

The rules and the reasons for them are in [`dev-docs/roles.md`](../../dev-docs/roles.md).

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

## Pieces that are lent out

The stock of an article includes what is lent out. A module that compares it with what is there asks how many pieces
are out:

```python
from modules.lent import lent_pieces

lent_pieces([entry.pk])  # {entry.pk: 2}, empty if nothing is lent out
```

Loans answers through `register_lent_provider()`, and only while it is enabled.
Reserved pieces and those held for a buyer are still there, so they don't count.

## When entries were last used

A module that looks for what nobody needs any more asks when entries were last used, for example lent out. The changes
of the entries themselves are in their history and in `updated_at`:

```python
from modules.last_use import last_uses

last_uses(InventoryEntry.objects.filter(inventory=inventory))  # {entry.pk: datetime}, without those no module used
```

A module answers through `register_last_use_provider()`, and only while it is enabled. Several modules can; the newest
use counts, and what is in use at the moment has the current time. An external module that needs this lists `last-use`
under `requires`.

## Pieces that got lost

A module that notices that pieces are missing lets the module that keeps such records do it:

```python
from modules.losses import recording_losses

with transaction.atomic(), recording_losses(user, inventory.pk) as recorder, locked_entries([entry.pk]) as entries:
    if recorder is None:  # nobody records it, or this person may not
        change_stock(entries[entry.pk], -3)
    else:
        reference = recorder.record(entry.pk, 3, piece_ids=[])  # also takes them out of the stock
```

`recorder.undo(reference)` takes it back. The order matters: `recording_losses()` takes the lock of the other
module, so it comes before `locked_entries()`. `may_record_losses(user, inventory.pk)` tells the same without a lock,
for a page that says what will happen.

Purchases answers through `register_losses_provider()` with a disposal that has the reason "lost", for members who
may record purchases, and only while it is enabled.

## Pieces held for buyers

A module that hands entries out asks how many pieces are held for buyers:

```python
from modules.holds import held_for_buyers

held_for_buyers([entry.pk])  # {entry.pk: 2}, empty if nothing is held
```

Sales answers through `register_holds_provider()`, and only while it is enabled.
Loans counts these pieces as taken from today on without an end.

## Entries that are still in use

What a module stores about an entry is deleted with it, like its loans. A module that keeps promises or open matters
there says so, and whoever deletes the entry gets the names first and has to confirm it:

```python
from modules.entry_uses import EntryUse, register_entry_uses_provider


def uses(entry_ids):
    return {EntryUse.LENT: ids_of_those_that_are_lent_out(entry_ids)}


register_entry_uses_provider("mymodule", uses)  # in ready()
```

There are four uses: `lent`, `reserved`, `problem` (returned with an open one) and `held` (for buyers). The provider is
only called while the module is enabled, gets many ids at once and must not need a query for each of them. A module
that needs this lists `entry-uses` under `requires`.

Code that deletes entries calls `delete_entries(ids, include_busy=False)` from `inventory/deleting.py` instead of
`delete()`. It deletes the contents too, and refuses with `entries_in_use` if one of them is in use:

```json
{"code": "entries_in_use", "params": {"uses": {"lent": {"count": 1, "entries": [{"uuid": "...", "name": "Drill"}]}}}}
```

Each use lists 20 names at most, `count` is the full number. `include_busy` confirms it. An entry in use never moves to
another inventory (`entry_in_use_cant_move`).

## Pieces that were sold

A module that records why recorded pieces are gone asks which of them were sold:

```python
from modules.sold import sold_pieces

sold_pieces([piece.pk])  # {piece.pk}, empty if it wasn't sold or is in stock again
```

Sales answers through `register_sold_provider()`, and only while it is enabled.
Purchases doesn't offer these pieces for a disposal.

## Columns in the export

A module can add columns to `entries.csv` in the export of an inventory:

```python
from modules.export_columns import register_export_columns

register_export_columns("<module-name>", ("weight",), weights)
```

`weights(user, inventory)` returns `{entry.pk: {"weight": 2}}`, or `None` if this
user may not have the columns. Members can export an inventory from Editor up, so
check there if your module is stricter. An export with an API key has no columns
of modules.

## Metrics

A module can add its own numbers to `/api/metrics/`:

```python
from modules.more_metrics import Gauge, register_metrics

register_metrics("<module-name>", my_gauges)  # my_gauges(user) returns a list of Gauge
```

Return only what the user may see. The module `metrics` shows instance
administrators the counts of every inventory, so decide whether being one is
enough for your numbers.

## Settings

A module that only needs a few settings doesn't need a model, an API or a form
for them. It lists them in `module.json`, for the whole instance
(administrators change them in the instance settings, next to the module) or for
each inventory (its Admins change them in the inventory settings):

```json
"settings": {
  "instance": [
    {"key": "keep_days", "label": "Days to keep messages", "type": "number", "default": 7, "min": 1, "max": 90}
  ],
  "inventory": [
    {"key": "public_default", "label": "New collections are public", "type": "bool"},
    {"key": "size", "label": "Size", "type": "select", "options": [{"value": "s", "label": "Small"}]}
  ]
}
```

- `key`, `label` and `type` are required, `description` and `default` are
  optional. Types: `string`, `secret`, `bool`, `number` (with optional `min` and
  `max`) and `select` (with `options`).
- Without a `default`, a `bool` is `false` and everything else is `None`.
- A `secret` is stored encrypted. The frontend only learns whether there is one.
- The texts are English. Translations are in the locale files, below
  `modules.<module-name>.settings.<key>`: `label`, `description` and
  `options.<value>`.

```python
from modules.module_settings import get_module_setting

get_module_setting("<module-name>", "keep_days")
get_module_setting("<module-name>", "public_default", inventory=inventory)
```

A stored value that doesn't fit any more, for example after an update with a lower
`max`, counts as not set. The settings of an inventory are shown on the module's
settings page if it has one, otherwise on a page of their own. They can only be
changed by people who are signed in, not with an API key.

## Notifications

A module notifies people with `notify_users()`. It registers its kinds of
notifications in the `ready()` of its app config and lists `notify` in its
`module.json`; a system check (`modules.E002`) fails if it doesn't:

```python
from modules.notify import register_notification_kind

register_notification_kind("<kind>", module="<module-name>")
```

A kind that concerns the whole instance and not one inventory is registered with
`about_inventory=False`, so the webhooks of inventories don't offer it.

```python
from account_auth.roles import members_who_may
from account_auth.services import notify_users

notify_users(
    members_who_may("edit", inventory), kind="<kind>", title="...", message="...", link="/app/...",
    inventory=inventory, entry=entry,
)
```

Call it once for everyone, not once per person, so that it counts as one event.
`inventory` also tells the webhooks of the inventory, which its Admins can see.
Leave it out for something the other members shouldn't hear about.
With a `source_key`, people who already have the notification get it updated
instead of a second one. `create_notification()` is for a single person.

A module that passes notifications on registers a handler:

```python
from modules.notify import register_notification_handler

register_notification_handler("<module-name>", store_for_sending)
```

It gets a `NotificationEvent` with the notifications that are new, in the same
transaction. It must not send anything itself, because it runs inside the request
or job. If it fails, the error is logged and the notifications in the app stay.

## Changes of entries

A module can hear about every entry that is created, updated, moved or deleted,
or whose quantity changes, no matter if it was done in the app, with an API key,
by the AI chat or through MCP:

```python
from inventory.entry_events import register_entry_event_handler

register_entry_event_handler("<module-name>", store_for_later)
```

The handler gets an `EntryEvent` with `kind`, `entry`, `changes` (the values
before and after, by field), `user`, `source` (one of `Source`, for example `app`
or `api_key`) and `source_name` (the name of the key or token). `moved_from` is the
ID of the inventory the entry was in before, if the same change moved it to another
one: what it was there is not for the members of the new one. As for notifications, it runs in the same
transaction as the change and only stores what it has to do. It also runs while
its module is disabled, so it checks that itself.

Attachments and further photos are in `changes` as `attachments` and `photos`, by ID and
only those that are new, gone or different. The name of an attachment can be personal:
don't pass it on, and don't store it without asking. Pieces are there in the same way as
`pieces`, with `serial_number`, `note` and `in_stock`. If the quantity changed together with
them, they are part of that event. `label_code` is there when a label that was printed in
advance is assigned to the entry or detached from it, not when a first print creates one.

Core stores these events as the history of the entry, which members see from Editor
up, or all of them if the inventory allows it. A module whose data not every
member may see doesn't put it into the entry.

A module that changes entries itself without `InventoryEntrySerializer` wraps the
change, so that the others hear about it:

```python
from inventory.entry_events import track_entry_changes

with track_entry_changes(entry):
    entry.quantity -= 1
    entry.save()
```

Tags, barcodes, field values, attachments, further photos, pieces and the label code are
only compared if they are named: `track_entry_changes(entry, ["attachments"])`. A module
from outside that names `pieces` lists `entry-event-pieces` under `requires`. The functions in
`inventory/pieces.py` do it themselves.

A change of many entries at once goes into `track_many(ids, relations)`, which needs the
same number of queries for ten entries as for hundreds. `entry_batch()` around several
changes says that they belong together: their events have the same `batch`, and handlers get
them at the end of the block. A handler that can store many events faster than one by one
passes `many=` to `register_entry_event_handler()`, a function that takes a list of events.
A module from outside that uses one of these lists `entry-event-batch` under `requires`.

Who did it comes from the request. Only code without one names the person, with
`entry_changes_by(user, source)`.

## Pictures of people

Where a module names members, it can show their pictures too. `images_in()` takes the
context of a serializer, which needs `request`, and asks the database once per request:

```python
from account_auth.profile_images import images_in

images_in(self.context).address(user.pk)
```

It is `None` for somebody without a picture, and for somebody whose picture the user of the
request may not see: only people of the same inventories and administrators of the instance
do. It doesn't know when a module hides a name, so the module also leaves out the picture
then. Public pages show no pictures. In the frontend, `Avatar` from
`@/components/avatar` shows the picture, or the initials without one.
A module from outside requires `profile-images`.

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

## Interval jobs

A job that has to run more often than once a day is registered the same way,
with the pause between two runs in seconds:

```python
from modules.interval_jobs import register_module_interval_job

register_module_interval_job("<module-name>: send messages", send_messages, seconds=5)
```

It runs in the scheduler process in a thread of its own, so it may wait for the
network. If it fails, the error is logged and it runs again after the pause. It
doesn't run if the instance sets `ENABLE_TASK_SCHEDULER=false`.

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
box, shelf and area pages, `dashboard` on the dashboard for the selected
inventory.

The slot `print-actions` is for modules that print labels on a printer. It is
shown above the label download on the code page. A component gets the
selected entries (`entryUuids`), the `inventoryUuid` and the chosen `options`
(`media`, `layout`, `name`, `content`, `grouping`), which are what the
download sends to `/api/codes/label-printer/`. A printer has one label size
in it: `onMediaChange(media)` chooses that size on the page, so the layouts
and the preview are the ones of the label that comes out. After printing, the
component calls `onPrinted()`, and the page loads label codes that were
created.

The labels come from core, so every printer prints the label that the
download gives:

```python
from inventory.label_contents import label_error, make_labels, read_label_options, read_label_uuids
from inventory.labels import LabelError, render_label

options = read_label_options(request.data, media="tze-12-360")  # the label size in the printer
entries, invalid_uuids = self.selected_entries(read_label_uuids(request.data))
if invalid_uuids:  # print all of the selection or nothing
    raise api_error(ApiError.INACCESSIBLE_ITEMS, params={"uuids": invalid_uuids})
use_urls = InstanceSettings.get_solo().qr_codes_include_url
try:
    labels = make_labels(entries, options, use_urls)  # creates the label codes that are missing
    images = [render_label(label, options.layout, options.media).image for label in labels]
except LabelError as error:
    raise label_error(error) from error
```

`make_labels()` doesn't check who may see the entries: `selected_entries()`
of `inventory.views.SelectedEntriesMixin` does, for a view that is an
`InventoryScopedAPIView`. An image is black and white, with one pixel for
each dot of the printer.

The dialog behind "Print label" in the action bar of an entry shows the same
slot, with that one entry.

A module can put buttons into the action bar on the article, box, shelf and area
pages, next to the QR code and the label. The module lists `entry-actions` and
registers each button in its `index.ts`:

```ts
import { HandHelpingIcon } from "lucide-react"
import { registerEntryAction } from "@/slots/slot-manager"
import LendDialog from "./LendDialog"

registerEntryAction({
  module: "<module-name>",
  name: "lend",
  labelKey: "<module-name>.lend",
  icon: HandHelpingIcon,
  entryTypes: ["article", "box"],  // all four pages if left out
  component: LendDialog,
})
```

The bar shows only the icon, with the translated label as its tooltip. On a
phone or tablet, the "…" button at the end of the bar lists every action by
its label, also those without room in the bar. A click renders the component,
usually a dialog, until it calls `onClose()`. It also gets the `entryUuid`,
the `entryType` and the `inventoryUuid`. Members whose role doesn't allow to
edit don't see the button; `action` names another action of the roles.

A module from outside lists `entry-actions` under `requires`, too.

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
`public-page`. A module from outside also lists `register-public-page` under `requires`.
Without `public-page`, neither its public pages nor its scan handler are used.

`registerUserSettingPage` does the same for the personal settings of a user. It
takes the same fields, its component gets no props, and the module lists
`user-setting-page`.

`registerListAction` adds an action for the entries that somebody selected in a
list (on the pages of areas and boxes). The module lists `list-actions`:

```ts
registerListAction({
  module: "<module-name>",
  id: "add",
  labelKey: "<module-name>.addSelected",
  icon: PlusIcon,
  entryTypes: ["article", "box"],
  component: AddDialog,
})
```

The action is in the menu "More" of the bar that shows up while entries are
being selected, on a phone in the sheet "Actions". The component gets the
selected `entries` and `onClose(done, result)`: `true` ends the selection,
`false` keeps it, and with a `result` of `{ changed, unchanged }` the bar says
how many entries changed. `onDeselect(uuids)` takes entries out of the
selection, for example those the server refused. While an entry of a type
outside `entryTypes` is selected, the action is off and says why.
A module from outside lists `list-actions` under `requires`, too.

The slot `scan-actions` is for buttons that do something with an entry whose
label was scanned, as loans does to lend and return it. It is shown in the
sheet of the scanner and on top of the page of an entry that the camera of a
phone opened. The component gets the `entry` and calls `onDone({ text, undo })`
when something was done: the text goes into the list of what was done, `undo`
is optional.

While the person keeps actions for the next codes (`keep`), `onDone` can also
hand over `kept`, with a label and the `values` the module needs to do the same
again. For each further code, the component is then rendered with
`repeat.values`: it does the same at once, shows no buttons, asks only what it
can't do without, and always ends with `onDone` or `repeat.onStop`.

The slot `more-print-actions` exists only in this fork, for buttons that print
labels in the other places, the two dialogs below. A module
needs the same `uses` value for it, `print-actions`. The component gets
`entryUuids`, `inventoryUuid` and the chosen `options`, names the label
size of its printer with `onMediaChange` (`null` gives the choice back), and
calls `onPrinted` when it has printed.
A module from outside lists `print-actions` under `requires`, too.

The dialog for printing the contents of a box, shelf or area shows this slot.
There, `options.contents` is set: the label lists the names of
what is inside. A module sends it to `read_label_options()` with the other
options, otherwise it prints the label without the names. One that stores labels
also keeps `lines` and `more` of `LabelContent`. A module from outside that
does this lists `print-contents` under `requires`.

Labels that are printed in advance don't belong to an entry yet. The dialog that
prints them shows the slot with `batch`, its `uuid` and how many codes are free
(`unassigned`), and with an empty `entryUuids`. A module prints each free code
once, without copies: `free_labels(batch, after, limit)` in
`inventory/label_batches.py` gives them in parts, and `code_content()` in
`inventory/label_contents.py` makes the label of a code. One that doesn't know `batch`
has nothing to print there. A module from outside that does this lists
`print-label-batches` under `requires`.

The labels come from core, so every printer prints the same ones:

```python
from inventory.label_contents import make_labels, read_label_options
from inventory.labels import render_label

options = read_label_options(request.data, media="tze-36-360")  # the label size of the printer
labels = make_labels(entries, options, use_urls)  # creates the label codes that are missing
render_label(labels[0], options.layout, options.media).image  # black and white, one pixel for each dot
```

`make_labels()` doesn't check access. Next to entries it takes label codes that
don't belong to an entry yet. A `LabelError` becomes an answer with `label_error()`.

The scan routes `/i/<code>` and `/i/<inventory>/<identifier>` are core routes,
since their URLs are printed on labels. One module can handle them before the
login with `registerScanHandler("<module-name>", MyScanRoute)`, as publicpage
does to show its public page to visitors who aren't signed in. When it doesn't
handle a scan, the component renders `<SessionGuard mode="protected" />`, so the
scan goes on to the entry or the login. Visitors aren't signed in, so the
frontend can't tell whether the module is enabled: the handler asks the
module's public API, which answers 404 while the module is disabled. Such a
module lists `public-page`, which the system check enforces for that API.
