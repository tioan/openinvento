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
  `entry-details` slot), `page` (its own page with a sidebar entry),
  `setting-page` (a per-inventory settings page), `user-setting-page` (a page in
  the personal settings), `notify` (notifications of its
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
manifest lists the slot's value (`entry-card` for `entry-details`). And a
Django system check (`modules.E001`) fails if a module's API has a view that
may be opened without signing in while its manifest doesn't list
`public-page`. A view passes if its `permission_classes` include one of DRF's
`IsAuthenticated`, `IsAdminUser`, `DjangoModelPermissions` or
`DjangoObjectPermissions` (the classes themselves, not subclasses; a module's
own permission class goes next to one of them). Views that override
`get_permissions()` and plain Django views count as anonymous, because the
check can't follow them.

Views that may be opened without signing in must not send stored photos as they
are, because a photo can hold the coordinates of where it was taken. Use
`public_image_response()` from `inventory/public_images.py`, which sends a copy
without metadata.

## Version of the module API

What this page describes is the contract between core and modules. Its version is
`API_VERSION` in `modules/contract.py`. Modules in this repository are changed
together with core and don't name it. A module from outside names the version it
was written for, and the later additions it needs:

```json
"api": 1,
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
opens that page. An older index than the last one is refused. An installed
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

## Settings

A module that only needs a few settings doesn't need a model, an API or a form
for them. It lists them in `module.json`, for the whole instance
(administrators change them in the instance settings, next to the module) or for
each inventory (its members change them in the inventory settings):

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
from account_auth.services import notify_users

notify_users(
    inventory.users.all(), kind="<kind>", title="...", message="...", link="/app/...",
    inventory=inventory, entry=entry,
)
```

Call it once for everyone, not once per person, so that it counts as one event.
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
box and area pages and in the shelf edit dialog.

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

`registerUserSettingPage` does the same for the personal settings of a user. It
takes the same fields, its component gets no props, and the module lists
`user-setting-page`.

The scan routes `/i/<code>` and `/i/<inventory>/<identifier>` are core routes,
since their URLs are printed on labels. One module can handle them before the
login with `registerScanHandler("<module-name>", MyScanRoute)`, as publicpage
does to show its public page to visitors who aren't signed in. When it doesn't
handle a scan, the component renders `<SessionGuard mode="protected" />`, so the
scan goes on to the entry or the login. Visitors aren't signed in, so the
frontend can't tell whether the module is enabled: the handler asks the
module's public API, which answers 404 while the module is disabled. Such a
module lists `public-page`, which the system check enforces for that API.
