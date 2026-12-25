"""Modules from outside of this repository: where they are stored, and which of them may run.

They are in DATA_DIRECTORY/modules/<name>/<version>/, and state.json there says which version is used. The app can
write to that directory, so nothing in it is a reason to run code. Whether a module may run is decided at every start,
by every process, before anything of it is imported:

- it comes with an entry signed by a key of the catalog (see signing.py), or
- EXTERNAL_MODULES_ALLOWED in the environment names its hash,

and its files are exactly the ones that were signed or hashed. Otherwise it isn't loaded and the instance settings show
why; the instance itself starts. EXTERNAL_MODULES=false switches all of them off.

A module is imported as modules.<name>, like the ones in this directory, by an importer that checks every file again
when it is read. So a file that is changed or added later doesn't run either, and compiled files are never used.

This protects against files that somebody managed to write. It doesn't limit what a module does once it runs: that is
the same as OpenInvento itself.
"""

import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass, field, replace
from importlib.machinery import SourceFileLoader
from importlib.util import spec_from_file_location
from pathlib import Path

from .contract import ContractProblem
from .manifest import (
    MANIFEST_FILE,
    VERSION,
    ManifestError,
    ModuleManifest,
    parse_manifest,
    version_key,
)
from .package import MODULE_NAME, package_digest
from .signing import ENTRY, SignatureError, read_signed

logger = logging.getLogger(__name__)

STATE_FILE = "state.json"
ENTRY_FILE = "entry.json"
_BUILT_IN_DIR = Path(__file__).resolve().parent
_ALLOWED = re.compile(rf"({MODULE_NAME.pattern}):sha256:([0-9a-f]{{64}})")

# A code that the frontend translates, and the English text for the log and the command line.
PROBLEMS = {
    "switched_off": "External modules are switched off with EXTERNAL_MODULES=false.",
    "files_missing": "Its files are missing. Install it again.",
    "files_changed": "Its files are not the ones that were installed.",
    "not_trusted": "It is neither signed by a trusted catalog nor listed in EXTERNAL_MODULES_ALLOWED.",
    "name_taken": "OpenInvento itself has something with this name.",
    "import_failed": "It could not be imported. The log has the details.",
    "start_failed": "The first start with this version failed. The log has the details.",
}


@dataclass
class ExternalModule:
    name: str
    manifest: ModuleManifest
    # The folder with its code, and the hash of every file in it by path relative to it.
    directory: Path
    hashes: dict[str, str] = field(default_factory=dict)

    @property
    def problem(self):
        return self.manifest.problem

    def fail(self, code, text=""):
        """Don't use the module from now on in this process."""
        problem = ContractProblem(code, text or PROBLEMS[code])
        self.manifest = replace(self.manifest, uses=(), problem=problem, instance_settings=(), inventory_settings=())
        logger.error("The external module %r is not loaded. %s", self.name, problem.text)


class ModuleStore:
    """The directory with the installed external modules."""

    def __init__(self, root):
        self.root = Path(root)

    def directory(self, name, version):
        """Holds the folder of the module and its signed entry. The names are checked: they come from a file."""
        if not MODULE_NAME.fullmatch(name) or not VERSION.fullmatch(version):
            raise ValueError(f"Invalid name or version of a module: {name!r} {version!r}.")
        return self.root / name / version

    def read_state(self):
        """The installed modules by name, each with at least its "version". Wrong entries are left out."""
        try:
            state = json.loads((self.root / STATE_FILE).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, RecursionError) as error:
            logger.error("The list of external modules can't be read: %s", error)
            return {}
        if not isinstance(state, dict):
            return {}
        return {
            name: entry for name, entry in sorted(state.items())
            if MODULE_NAME.fullmatch(name) and isinstance(entry, dict)
            and isinstance(entry.get("version"), str) and VERSION.fullmatch(entry["version"])
        }

    @contextlib.contextmanager
    def locked(self):
        """Only one process at a time changes the files here."""
        self.root.mkdir(parents=True, exist_ok=True)
        with open(self.root / "state.lock", "w") as lock:
            _lock(lock, wait=True)
            yield

    def try_lock(self, name):
        """Lock something that takes longer. Returns a file that holds the lock until it is closed, or None."""
        self.root.mkdir(parents=True, exist_ok=True)
        lock = open(self.root / f"{name}.lock", "w")  # noqa: SIM115 - the caller closes it
        if _lock(lock, wait=False):
            return lock
        lock.close()
        return None

    def is_locked(self, name):
        lock = self.try_lock(name)
        if lock is None:
            return True
        lock.close()
        return False

    @contextlib.contextmanager
    def change_state(self):
        """Change the list of installed modules: yields it, and stores it if nothing fails."""
        self.root.mkdir(parents=True, exist_ok=True)
        with self.locked():
            state = self.read_state()
            yield state
            write_json(self.root / STATE_FILE, state)

    def add(self, package, entry=None):
        """Store the files of a package, and its signed entry. It isn't used before change_state() names it."""
        target = self.directory(package.name, package.manifest.version)
        self.root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.root, prefix=".new-") as directory:
            new = Path(directory) / "version"
            for path, content in package.files.items():
                (new / path).parent.mkdir(parents=True, exist_ok=True)
                (new / path).write_bytes(content)
            if entry is not None:
                write_json(new / ENTRY_FILE, entry)
            target.parent.mkdir(exist_ok=True)
            if target.exists():
                # Out of the way first: a directory can't be replaced by another one.
                os.replace(target, Path(directory) / "old")
            os.replace(new, target)
        return target

    def renew_entry(self, name, version, document, files):
        """Replace the signed entry of an installed version with a new one for the very same files.

        Returns whether it did. A module that came without an entry is left alone: EXTERNAL_MODULES_ALLOWED decides
        about that one.
        """
        base = self.directory(name, version)
        try:
            if json.loads((base / ENTRY_FILE).read_text(encoding="utf-8")) == document:
                return False
            contents = _read_files(base / name)
        except (OSError, ValueError, RecursionError):
            return False
        if {f"{name}/{path}": hashlib.sha256(content).hexdigest() for path, content in contents.items()} != files:
            return False
        write_json(base / ENTRY_FILE, document)
        return True

    def discard(self, name, version):
        """Delete the files of one version, and the folder of the module with the last one."""
        directory = self.directory(name, version)
        shutil.rmtree(directory, ignore_errors=True)
        with contextlib.suppress(OSError):
            directory.parent.rmdir()

    def prune(self, name, keep):
        """Delete all versions of a module but those to keep."""
        for directory in self.directory(name, "0.0.0").parent.iterdir():
            if VERSION.fullmatch(directory.name) and directory.name not in keep:
                self.discard(name, directory.name)

    def check(self, name, version, allowed, keys):
        """Check an installed version. Returns an ExternalModule, with a problem if it may not run."""
        base = self.directory(name, version)
        module = ExternalModule(name, ModuleManifest(name=name, description="", uses=(), version=version), base / name)
        try:
            contents = _read_files(base / name)
        except FileNotFoundError:
            module.fail("files_missing")
            return module
        except OSError as error:
            module.fail("files_changed", f"{PROBLEMS['files_changed']} {error}")
            return module
        hashes = {f"{name}/{path}": hashlib.sha256(content).hexdigest() for path, content in contents.items()}
        if (name, package_digest(hashes)) not in allowed:
            code, text = self._check_entry(base / ENTRY_FILE, name, version, hashes, keys)
            if code:
                module.fail(code, text)
                return module
        try:
            manifest = parse_manifest(name, contents.get(MANIFEST_FILE, b""), external=True)
        except ManifestError as error:
            module.fail("files_changed", str(error))
            return module
        if manifest.version != version:
            module.fail("files_changed")
            return module
        module.manifest = manifest
        module.hashes = {path: hashes[f"{name}/{path}"] for path in contents}
        return module

    def _check_entry(self, path, name, version, hashes, keys):
        """Return (code, text) of the problem with the signed entry of a module, or (None, None)."""
        try:
            entry = read_signed(ENTRY, json.loads(path.read_text(encoding="utf-8")), keys)
        except FileNotFoundError:
            return "not_trusted", PROBLEMS["not_trusted"]
        except (OSError, RecursionError, ValueError) as error:
            # Includes SignatureError.
            reason = f" {error}" if isinstance(error, SignatureError) else ""
            return "not_trusted", PROBLEMS["not_trusted"] + reason
        if (entry.get("name"), entry.get("version")) != (name, version) or entry.get("files") != hashes:
            return "files_changed", PROBLEMS["files_changed"]
        return None, None


def _lock(file, wait):
    try:
        import fcntl
    except ImportError:
        # Windows, where only the development server runs.
        return True
    try:
        fcntl.flock(file, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
    except BlockingIOError:
        return False
    return True


def write_json(path, data):
    temporary = path.with_name(f".{path.name}.{os.getpid()}")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _read_files(directory):
    """The content of all files below directory by relative path. Raises OSError for anything but plain files."""
    if directory.is_symlink() or not directory.is_dir():
        raise FileNotFoundError(directory)

    def stop(error):
        raise error

    contents = {}
    for root, directories, names in os.walk(directory, onerror=stop):
        for path in (Path(root, name) for name in (*directories, *names)):
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                raise OSError(f"{path.name!r} is not a plain file.")
        for path in (Path(root, name) for name in names):
            contents[path.relative_to(directory).as_posix()] = path.read_bytes()
    return contents


class _CheckedLoader(SourceFileLoader):
    """Loads a source file only if it still is the one that was checked, and never a compiled one."""

    def __init__(self, fullname, path, digest):
        super().__init__(fullname, path)
        self.digest = digest

    def path_stats(self, path):
        # Without these, Python neither reads nor writes a compiled file.
        raise OSError("Compiled files of external modules are not used.")

    def get_data(self, path):
        content = super().get_data(path)
        if hashlib.sha256(content).hexdigest() != self.digest:
            raise ImportError(f"{path} has changed since OpenInvento started.")
        return content


class _Finder:
    """Finds modules.<name> and everything below it for the external modules that may run, and nothing else there."""

    @staticmethod
    def find_spec(fullname, path=None, target=None):
        package, _, rest = fullname.partition(".")
        name, *inner = rest.split(".")
        module = _loaded.get(name)
        if package != "modules" or module is None or (module.problem and module.problem.code == "name_taken"):
            return None
        if module.problem:
            raise ModuleNotFoundError(f"{fullname!r} belongs to an external module that is not loaded.", name=fullname)
        base = "/".join(inner)
        for file, is_package in ((f"{base}/__init__.py".lstrip("/"), True), (f"{base}.py", False)):
            if file in module.hashes:
                location = str(module.directory / file)
                loader = _CheckedLoader(fullname, location, module.hashes[file])
                folders = [str(Path(location).parent)] if is_package else None
                return spec_from_file_location(fullname, location, loader=loader, submodule_search_locations=folders)
        # Not None: Python would go on to look for the file itself and run one that nobody has checked.
        raise ModuleNotFoundError(f"No module named {fullname!r}", name=fullname)


_loaded: dict[str, ExternalModule] = {}


def parse_allowed(values):
    """Read EXTERNAL_MODULES_ALLOWED: a list of <name>:sha256:<hash>. Raises ValueError."""
    allowed = set()
    for value in values:
        match = _ALLOWED.fullmatch(value)
        if not match:
            raise ValueError(f"{value!r} is not <module>:sha256:<hash>.")
        allowed.add(match.groups())
    return allowed


def is_reserved(name, core_apps=()):
    """Whether OpenInvento has a module, a file or a Django app with this name itself."""
    labels = {app.removesuffix("Config").split(".apps.")[0].split(".")[-1] for app in core_apps}
    return name in labels or (_BUILT_IN_DIR / name).exists() or (_BUILT_IN_DIR / f"{name}.py").exists()


def load_external_modules(root, *, enabled=True, allowed=(), keys=(), core_apps=()):
    """Check the installed external modules and make those that may run importable. Called once by the settings."""
    store = ModuleStore(root)
    _loaded.clear()
    for name, entry in store.read_state().items():
        version = entry["version"]
        if enabled and not is_reserved(name, core_apps):
            _loaded[name] = store.check(name, version, allowed, keys)
            if entry.get("failed") and not _loaded[name].problem:
                _loaded[name].fail("start_failed")
            continue
        module = ExternalModule(name, ModuleManifest(name=name, description="", uses=(), version=version), store.directory(name, version) / name)
        module.fail("name_taken" if enabled else "switched_off")
        _loaded[name] = module
    if _loaded and _Finder not in sys.meta_path:
        sys.meta_path.insert(0, _Finder)
    return dict(_loaded)


def get_external_module(name):
    """The installed external module with this name, or None. It may have a problem."""
    return _loaded.get(name)


def get_external_modules():
    return tuple(_loaded.values())


def newer_than(version, other):
    return version_key(version) > version_key(other)
