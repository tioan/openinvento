"""The catalog of external modules: a signed list of reviewed versions, and installing from it.

MODULE_CATALOG_URL names the address of the index, a signed document (see signing.py) with

    counter     goes up with every index, so that an older one with less withdrawals is noticed
    created     optional, the day it was signed, for the administrator
    modules     the signed entries, one for each version: name, version, url, files (hashes) and manifest (module.json)
    withdrawn   versions that nobody should use any more: name, version and reason

It is only loaded when an administrator opens the page. An entry stays signed on its own, because it is stored next to
the installed module and checked at every start. When the catalog changes its key, the entries of installed versions are
replaced with the newly signed ones while the instance trusts both keys.

Installing takes a while, so it runs in a thread, one at a time. Its progress is in a file, because the next request
can end up in another process.
"""

import contextlib
import io
import json
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import urljoin, urlsplit

import requests
from django.conf import settings
from django.db import close_old_connections

from openinvento.api_errors import ApiError

from .external import (
    ModuleStore,
    get_external_module,
    is_reserved,
    newer_than,
    write_json,
)
from .manifest import (
    VERSION,
    ManifestError,
    ModuleManifest,
    parse_manifest,
    version_key,
)
from .package import MAX_SIZE, MODULE_NAME, PackageError, read_package
from .signing import ENTRY, INDEX, SignatureError, read_signed
from .trial import TrialError, run_trial

logger = logging.getLogger(__name__)

MAX_INDEX_SIZE = 5 * 1024 * 1024
# To connect, and between two parts of an answer. The limit for a whole download is separate.
TIMEOUT = (10, 30)
DOWNLOAD_LIMIT = 300
CATALOG_FILE = "catalog.json"
# Problems of an installed module (see external.py) that go away when the same version is installed again.
REINSTALL_SOLVES = {"files_missing", "files_changed", "not_trusted", "start_failed"}
JOB_FILE = "job.json"


class CatalogError(Exception):
    """Something that an administrator gets to see, as a code of the API and an optional text."""

    def __init__(self, error, detail=""):
        super().__init__(detail or error.value[1])
        self.error, self.detail = error, detail

    @property
    def code(self):
        return self.error.name.lower()


@dataclass(frozen=True)
class CatalogEntry:
    name: str
    version: str
    url: str
    files: dict[str, str]
    manifest: ModuleManifest
    # The signed document, to be stored with the module.
    document: dict = field(repr=False)


@dataclass(frozen=True)
class Catalog:
    counter: int
    entries: tuple[CatalogEntry, ...]
    # (name, version) -> reason
    withdrawn: dict[tuple[str, str], str]
    # The day it was signed, or None if it doesn't say so.
    created: date | None = None

    def versions(self, name):
        """The versions of a module that can be installed, the newest first."""
        entries = [entry for entry in self.entries if entry.name == name and (name, entry.version) not in self.withdrawn]
        return sorted(entries, key=lambda entry: version_key(entry.version), reverse=True)


def is_configured():
    return bool(settings.MODULE_CATALOG_URL and settings.MODULE_CATALOG_KEYS and settings.EXTERNAL_MODULES_ENABLED)


def _store():
    return ModuleStore(settings.EXTERNAL_MODULES_DIR)


def is_allowed_url(url):
    """https, or http on this machine for tests."""
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return False
    return bool(host) and (parts.scheme == "https" or (parts.scheme == "http" and host in ("127.0.0.1", "::1", "localhost")))


def download(url, limit):
    """Return the content behind a URL. Redirects are followed, but only to addresses that are allowed."""
    end = time.monotonic() + DOWNLOAD_LIMIT
    for _ in range(6):
        if not is_allowed_url(url):
            raise CatalogError(ApiError.MODULE_DOWNLOAD_FAILED, f"{url} is not an https address.")
        try:
            with requests.get(url, timeout=TIMEOUT, stream=True, allow_redirects=False) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers["Location"])
                    continue
                response.raise_for_status()
                content = bytearray()
                for part in response.iter_content(64 * 1024):
                    content += part
                    if len(content) > limit:
                        raise CatalogError(ApiError.MODULE_DOWNLOAD_FAILED, f"{url} is larger than allowed.")
                    if time.monotonic() > end:
                        raise CatalogError(ApiError.MODULE_DOWNLOAD_FAILED, f"{url} took too long.")
                return bytes(content)
        except requests.RequestException as error:
            logger.warning("Could not load %s: %s", url, error)
            raise CatalogError(ApiError.MODULE_DOWNLOAD_FAILED, f"{url} could not be loaded.") from None
    raise CatalogError(ApiError.MODULE_DOWNLOAD_FAILED, "Too many redirects.")


def _is_name_and_version(name, version):
    return isinstance(name, str) and bool(MODULE_NAME.fullmatch(name)) and isinstance(version, str) and bool(VERSION.fullmatch(version))


def _read_entry(document, index_url):
    """Read one signed entry. Raises ValueError, also for a wrong signature."""
    data = read_signed(ENTRY, document, settings.MODULE_CATALOG_KEYS)
    name, version, files, url = (data.get(key) for key in ("name", "version", "files", "url"))
    if not _is_name_and_version(name, version) or not isinstance(url, str) or not isinstance(files, dict):
        raise ValueError("An entry of the catalog is incomplete.")
    manifest = parse_manifest(name, json.dumps(data.get("manifest")).encode(), external=True)
    if manifest.version != version:
        raise ValueError(f"The entry for {name} {version} belongs to another version.")
    return CatalogEntry(name=name, version=version, url=urljoin(index_url, url), files=files, manifest=manifest, document=document)


def read_index(content, index_url):
    """Check the content of an index. Raises CatalogError if it can't be trusted as a whole."""
    try:
        data = read_signed(INDEX, json.loads(content), settings.MODULE_CATALOG_KEYS)
    except SignatureError as error:
        raise CatalogError(ApiError.MODULE_CATALOG_INVALID, str(error)) from None
    except (ValueError, RecursionError):
        raise CatalogError(ApiError.MODULE_CATALOG_INVALID, "It is not a signed document.") from None
    counter, documents, withdrawn = data.get("counter"), data.get("modules"), data.get("withdrawn")
    if not isinstance(counter, int) or isinstance(counter, bool) or not isinstance(documents, list) or not isinstance(withdrawn, list):
        raise CatalogError(ApiError.MODULE_CATALOG_INVALID, "The index is incomplete.")
    entries = []
    for document in documents:
        try:
            entries.append(_read_entry(document, index_url))
        except (ManifestError, ValueError) as error:
            # Maybe made for a later version of OpenInvento. The others can still be used.
            logger.warning("An entry of the module catalog is ignored: %s", error)
    reasons = {}
    for item in withdrawn:
        # Not ignored: a withdrawal that can't be read would go unnoticed.
        if not isinstance(item, dict) or not _is_name_and_version(item.get("name"), item.get("version")):
            raise CatalogError(ApiError.MODULE_CATALOG_INVALID, "The list of withdrawn versions can't be read.")
        reasons[item["name"], item["version"]] = str(item.get("reason", ""))[:500]
    try:
        created = date.fromisoformat(data.get("created"))
    except (TypeError, ValueError):
        created = None
    return Catalog(counter=counter, entries=tuple(entries), withdrawn=reasons, created=created)


def _read_json(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def load_catalog():
    """Load the index, and refuse one that is older than the last one seen from the same address."""
    if not is_configured():
        raise CatalogError(ApiError.MODULE_CATALOG_NOT_CONFIGURED)
    url, store = settings.MODULE_CATALOG_URL, _store()
    catalog = read_index(download(url, MAX_INDEX_SIZE), url)
    with store.locked():
        seen = _read_json(store.root / CATALOG_FILE)
        if seen.get("url") == url and isinstance(seen.get("counter"), int) and catalog.counter < seen["counter"]:
            raise CatalogError(ApiError.MODULE_CATALOG_OUTDATED)
        write_json(store.root / CATALOG_FILE, {
            "url": url, "counter": catalog.counter,
            "withdrawn": [{"name": name, "version": version, "reason": reason} for (name, version), reason in catalog.withdrawn.items()],
        })
        _renew_entries(catalog, store)
    notify_about_withdrawn()
    return catalog


def _renew_entries(catalog, store):
    """Take over new signatures for what is installed, also for a withdrawn version: it isn't switched off."""
    entries = {(entry.name, entry.version): entry for entry in catalog.entries}
    for name, installed in store.read_state().items():
        entry = entries.get((name, installed["version"]))
        if entry and store.renew_entry(name, entry.version, entry.document, entry.files):
            logger.info("Took over the new signature of the module %s %s.", name, entry.version)


def starts_again(name):
    """Whether a module that wasn't loaded would be with the next start, because it was installed or signed again."""
    store = _store()
    installed = store.read_state().get(name)
    if not installed or installed.get("failed") or not needs_reinstallation(name, installed["version"]):
        return False
    return store.check(name, installed["version"], settings.EXTERNAL_MODULES_ALLOWED, settings.MODULE_CATALOG_KEYS).problem is None


def needs_reinstallation(name, version):
    """Whether the installed version isn't loaded for a reason that installing it again can solve."""
    module = get_external_module(name)
    return bool(module and module.problem and module.problem.code in REINSTALL_SOLVES and module.manifest.version == version)


def withdrawn_reason(name, version):
    """Why the catalog has withdrawn a version, as of the last time it was loaded, or None."""
    withdrawn = _read_json(_store().root / CATALOG_FILE).get("withdrawn")
    for item in withdrawn if isinstance(withdrawn, list) else ():
        if isinstance(item, dict) and (item.get("name"), item.get("version")) == (name, version):
            return str(item.get("reason", ""))
    return None


def notify_about_withdrawn():
    """Tell the administrators once about each installed version that was withdrawn. It isn't switched off."""
    from account_auth.models import CustomUser
    from account_auth.services import notify_users

    for name, installed in _store().read_state().items():
        reason = withdrawn_reason(name, installed["version"])
        if reason is None:
            continue
        notify_users(
            CustomUser.objects.filter(is_superuser=True), kind="module_withdrawn",
            title=f"External module withdrawn: {name} {installed['version']}",
            message=reason or "The catalog advises against using this version.",
            link="/app/settings?tab=admin", metadata={"module": name, "version": installed["version"]},
            source_key=f"module-withdrawn:{name}:{installed['version']}",
        )


# Installing


def fetch_package(entry):
    """Download a version and check it against its signed entry."""
    try:
        package = read_package(io.BytesIO(download(entry.url, MAX_SIZE)))
    except PackageError as error:
        raise CatalogError(ApiError.MODULE_PACKAGE_INVALID, str(error)) from None
    if (package.name, package.manifest.version, package.hashes) != (entry.name, entry.version, entry.files):
        raise CatalogError(ApiError.MODULE_PACKAGE_INVALID, "The files are not the ones the catalog has signed.")
    return package


def install_package(package, document=None):
    """Try a package and install it, for the next start. The version until now stays until then."""
    name, version = package.name, package.manifest.version
    store = _store()
    current = store.read_state().get(name)
    if package.manifest.problem:
        raise CatalogError(ApiError.MODULE_INCOMPATIBLE, package.manifest.problem.text)
    if is_reserved(name, settings.CORE_APPS):
        raise CatalogError(ApiError.MODULE_PACKAGE_INVALID, f"OpenInvento itself has something with the name {name!r}.")
    if current and newer_than(current["version"], version):
        raise CatalogError(ApiError.MODULE_OLDER_VERSION, f"Version {current['version']} is installed. Its tables may not fit an older one.")
    try:
        run_trial(package, document)
    except TrialError as error:
        raise CatalogError(ApiError.MODULE_TRIAL_FAILED, str(error)) from None
    store.add(package, document)
    with store.change_state() as state:
        # Read again: it may have changed during the trial.
        state[name] = {"version": version, "started": False}
    running = get_external_module(name)
    keep = {version, *([current["version"]] if current else []), *([running.manifest.version] if running else [])}
    store.prune(name, keep=keep)


def job_status():
    """The last installation: {"state": "running" | "done" | "failed", ...}, or None."""
    store = _store()
    job = _read_json(store.root / JOB_FILE)
    if job.get("state") == "running" and not store.is_locked(JOB_FILE):
        # The process that worked on it has ended, for example because of a restart.
        return {**job, "state": "failed", "error": {"code": "module_installation_interrupted", "detail": ""}}
    return job or None


def start_installation(name, version):
    """Install a version from the catalog in the background. Raises CatalogError if another one is running."""
    entry = next((entry for entry in load_catalog().versions(name) if entry.version == version), None)
    if entry is None:
        raise CatalogError(ApiError.MODULE_NOT_IN_CATALOG)
    store = _store()
    lock = store.try_lock(JOB_FILE)
    if lock is None:
        raise CatalogError(ApiError.MODULE_BUSY)
    job = {"name": name, "version": version, "state": "running", "step": "download"}
    try:
        write_json(store.root / JOB_FILE, job)
        threading.Thread(target=_install, args=(entry, job, lock), name=f"install-{name}", daemon=True).start()
    except BaseException:
        lock.close()
        raise
    return job


def _install(entry, job, lock):
    path = _store().root / JOB_FILE
    result = {"state": "done"}
    try:
        package = fetch_package(entry)
        write_json(path, {**job, "step": "trial"})
        install_package(package, entry.document)
    except CatalogError as error:
        logger.warning("The module %s %s was not installed: %s", entry.name, entry.version, error)
        result = {"state": "failed", "error": {"code": error.code, "detail": error.detail}}
    except Exception:
        logger.exception("The module %s %s was not installed", entry.name, entry.version)
        result = {"state": "failed", "error": {"code": "internal_server_error", "detail": ""}}
    finally:
        with contextlib.suppress(OSError):
            write_json(path, {**job, **result})
        lock.close()
        close_old_connections()


def remove_module(name, delete_data=False):
    """Remove a module that is disabled. Its tables stay unless delete_data is set."""
    from django.apps import apps
    from django.core.management import call_command

    from account_auth.models import InstanceSettings, ModuleSetting

    store = _store()
    if name not in store.read_state():
        raise CatalogError(ApiError.MODULE_UNAVAILABLE)
    if name in InstanceSettings.get_solo().enabled_modules:
        raise CatalogError(ApiError.MODULE_STILL_ENABLED)
    lock = store.try_lock(JOB_FILE)
    if lock is None:
        raise CatalogError(ApiError.MODULE_BUSY)
    with lock:
        if delete_data:
            if not apps.is_installed(f"modules.{name}"):
                raise CatalogError(ApiError.MODULE_NOT_LOADED)
            call_command("migrate", name, "zero", interactive=False, verbosity=0)
            ModuleSetting.objects.filter(module=name).delete()
        with store.change_state() as state:
            state.pop(name, None)
        store.prune(name, keep=())


# What happens at the start, connected to the signals of migrate in openinvento/apps.py


def _new_modules():
    """The modules that this process has loaded and that were installed since the last start."""
    loaded = {}
    for name, installed in _store().read_state().items():
        module = get_external_module(name)
        if installed.get("started") is False and module and not module.problem and module.manifest.version == installed["version"]:
            loaded[name] = installed["version"]
    return loaded


def keep_database_copy(**kwargs):
    """Before the migrations of a new version run: keep a copy of the database, the last three of them."""
    from openinvento.backup import copy_database

    new = _new_modules()
    plan = kwargs.get("plan") or []
    if not any(migration.app_label in new for migration, _backwards in plan):
        return
    folder = _store().root / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-before-{'-'.join(sorted(new))[:100]}.sqlite3"
    copy_database(target)
    logger.info("Kept a copy of the database before the migrations of external modules: %s", target)
    for old in sorted(folder.glob("*.sqlite3"))[:-3]:
        old.unlink()


def finish_installations(**kwargs):
    """After the migrations: the new versions run, so the ones before them can go."""
    new = _new_modules()
    if not new:
        return
    store = _store()
    with store.change_state() as state:
        for name, version in new.items():
            if state.get(name, {}).get("version") == version:
                state[name] = {"version": version}
    for name, version in new.items():
        store.prune(name, keep={version})


def abandon_new_modules():
    """After a failed start: leave the modules out that were installed since the last good one. Returns their names.

    They stay installed, so that the instance settings can say what happened, until they are removed or updated.
    """
    with _store().change_state() as state:
        names = [name for name, installed in state.items() if installed.get("started") is False and not installed.get("failed")]
        for name in names:
            state[name]["failed"] = True
    return names
