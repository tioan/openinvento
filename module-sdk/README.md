# External modules

An external module is installed on a running OpenInvento, without building an
image. It is built like a module in this repository; read
[`backend/modules/README.md`](../backend/modules/README.md) first, above all the
part about external modules. This directory has what is needed on top:

- `example/`: a complete module, notes about articles and boxes.
- `pack.py`: builds the ZIP file.
- `theme.css`: the colors of OpenInvento for the style sheet of a module.
- `release.yml`: a GitHub workflow for the repository of a module, which builds it
  and attaches the ZIP file and its hash to a release.

An external module runs with the same rights as OpenInvento itself. Only install
one that you trust.

The files in `example/` and `release.yml` are under the
[MIT License](example/LICENSE), so that you can start your own module from them.
Everything else here is under the license of OpenInvento.

## Files

```
example/
  LICENSE                   the one that module.json names
  example_notes/            the backend, named like the module
    module.json             also with version, api and license
    apps.py, models.py, urls.py, migrations/ ...
    frontend/locales/       en.json, de.json, ...
  frontend/                 the source of the frontend, not part of the ZIP file
    index.ts                registers pages and components
    style.css
```

## Develop

In a checkout of OpenInvento, link the two folders, so that the module runs like
one of the repository:

```
ln -s ../../module-sdk/example/example_notes backend/modules/example_notes
ln -s ../../module-sdk/example/frontend frontend/modules/example_notes
```

`manage.py makemigrations example_notes` creates the migrations. Lower the
dependency on the migration of a core app to the oldest one that has what the
module uses, otherwise the module needs the newest OpenInvento. The texts in
`frontend/locales/` are only loaded for an installed module.

Remove the links before you test the ZIP file: a module in the repository comes
first.

## Frontend

The source imports the same things as a module in the repository, but only those
in [`module-api.ts`](../frontend/src/slots/module-api.ts): React, a few functions
of React Router and react-i18next, the `register...` functions, the API functions
and a first set of components. The build replaces these imports with what the
running page provides, because there may be only one React in it. Anything else
from `@/...` stops the build. Other packages, for example the icons of
`lucide-react`, become part of the module.

The API of the module is below `/api/external/<module-name>/`. Each view says which
role it needs, and the frontend hides what the role doesn't allow (`useCan`).

The texts of `frontend/locales/<language>.json` are added below
`modules.<module-name>`, so `"name"` is `t("modules.<module-name>.name")`.
`name` and `description` are also shown in the instance settings. English is the
fallback for a missing language.

The style sheet only has the classes the module uses, with a prefix of its own.
See `example/frontend/style.css`. Classes without the prefix only work by chance.

## Build and install

Needs Python 3.12 or later, Node.js, and `pnpm install` in `frontend/`:

```
python3 module-sdk/pack.py module-sdk/example --out dist
```

Building can run code of the module, for example a Tailwind plugin that its style
sheet names. Build a module of somebody else only where that does no harm, such as
a CI job without secrets.

It prints the hash of the module. The same source and the same versions of the
packages in `frontend/pnpm-lock.yaml` always give the same hash, so a reviewer
can compare a ZIP file with its source.

If the module has npm packages of its own, put its `package.json` and
`pnpm-lock.yaml` next to `frontend/` and run `pnpm install --ignore-workspace`
there first.

Without a signature, a module only runs if the environment of OpenInvento names
that hash:

```
EXTERNAL_MODULES_ALLOWED=example_notes:sha256:<hash>
```

In a container:

```
docker cp dist/example_notes-2.0.0.zip openinvento:/tmp/
docker exec --user app openinvento python manage.py module install /tmp/example_notes-2.0.0.zip
docker restart openinvento
```

Then enable it in the instance settings.

## Release

Keep the module in a repository of its own, with the same files at the top as
`example/`. Copy `release.yml` to `.github/workflows/` there and enter the commit
of OpenInvento it is built with. A tag like `v1.2.0` then creates a release with
the ZIP file and its hash.

To get into a catalog, the author names the repository, the commit and the hash.
The catalog builds the module from its source again and only takes it if the hash
is the same.
