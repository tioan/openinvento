# Contributing to OpenInvento

Thank you for your interest in contributing to OpenInvento!

We welcome bug fixes, improvements, documentation updates, new features, and
other contributions that help improve the project.

## Contributor License Agreement

Before contributing to OpenInvento, please read the
[OpenInvento Contributor License Agreement](https://github.com/openinvento/openinvento/blob/main/CLA/CLA_v1.md).

All contributions submitted through GitHub must be covered by the
OpenInvento Contributor License Agreement.

When opening a pull request, you must accept the Contributor License Agreement.
The required comment is:

> I have read and understood the Contributor License Agreement, and I hereby agree to its terms.

By posting this comment, you confirm that:

- you have read and understood the OpenInvento Contributor License Agreement;
- you have the right and authority to submit the contribution;
- you agree to the terms of the Contributor License Agreement; and
- you grant the rights described in the Contributor License Agreement to the Project.

The CLA check will verify the acceptance and the contributors associated with
the pull request before the pull request can be merged.

If you cannot agree to the Contributor License Agreement, please do not submit
the contribution.

### Existing Contributors

If you have previously contributed to OpenInvento, you may need to accept the
current version of the Contributor License Agreement for a new contribution.

Each contribution is governed by the version of the Contributor License
Agreement accepted for that contribution.

## Pull Requests

Please keep pull requests focused on a specific change whenever possible.

Before submitting a pull request:

1. Make sure your changes are tested.
2. Update the documentation if necessary.
3. Read the current Contributor License Agreement.
4. Post the required CLA acceptance comment.
5. Provide a clear description of what your pull request changes and why.

Pull requests may be reviewed, modified, or declined by the project maintainers.

## Code Style

Please follow the existing code style and conventions used throughout the
project.

Keep changes consistent with the surrounding code and avoid unrelated changes
in the same pull request.

* Do not hardcode text strings. Always use i18n keys and translations. For new keys, always use nested structure.
For example: `const { t } = useTranslation();` and `<h1>{t('welcome')}</h1>`
Tip: For local development, the VSC extension "i18n Ally" is very helpful. It allows you to see all translations in one place and quickly add new keys.
* All pages have to be responsive and work on mobile devices. Use the Tailwind CSS responsive utilities to achieve this.
* All pages and components have to have a dark mode. Use the Tailwind CSS `dark:` utilities to achieve this or use defined default styles like `className: "card-bg"`

## Specifications and Tests

Larger changes are described in `specs/`. Read `specs/README.md` first. It explains the files and how to work with them by hand or with any tool.

For every change that adds or changes behavior:

* Write the tests first and see them fail for the right reason. Then make them pass. A bug fix needs at least one test that fails without the fix.
* Run the complete checks before you open a pull request, not only the new tests: `python manage.py test`, `ruff check .` and `bandit -r . --exclude .venv,data,build` in `backend/`, and `pnpm run build` and `pnpm run i18n:check` in `frontend/`. Do not add new findings to `ruff` or ESLint. Name everything you could not run in the pull request.
* Provide a new function through the API first. The frontend is a client of the API and holds no business logic.
* Write the texts that the API returns in English. The frontend shows its texts in the language of the user (see Code Style).
* Keep network code working with IPv4, with IPv6 and with both. Test it with an IPv6 address, for example `::1`.

### Running the backend checks in a container

A container is optional. The commands above work on the host. If you prefer a container, `docker/test-backend.sh` runs the checks with Podman or Docker. It uses Podman if installed and otherwise Docker. Set `CONTAINER_ENGINE` to choose:

```sh
docker/test-backend.sh                       # tests, ruff and bandit
docker/test-backend.sh test inventory.tests.tests_barcodes
CONTAINER_ENGINE=docker docker/test-backend.sh
```

Without the script, the same steps work with either engine. Replace `podman` with `docker` for Docker:

```sh
podman build --file docker/backend-test.Containerfile --tag openinvento-backend-test backend
podman run --rm \
  --volume "$PWD/backend:/app:ro" \
  --env SECRET_KEY=temporary-secret-key-for-tests \
  --env OPENINVENTO_MODULES=loans \
  --env DATA_DIRECTORY=/tmp/data \
  openinvento-backend-test python manage.py test
```

## Reporting Issues

If you find a bug or have a feature request, please open an issue and provide
as much relevant information as possible.

For security-related issues, please follow the project's security reporting
process instead of publicly disclosing the vulnerability.

## License

By contributing to OpenInvento, you agree to the
[OpenInvento Contributor License Agreement](https://github.com/openinvento/openinvento/blob/main/CLA/CLA_v1.md).