"""The ZIP file an external module comes in, and the hash that stands for its content.

It holds one folder named like the module, built like a module in this directory, with its frontend prebuilt:

    my_module/module.json     with "version", "api" and "license" as well
    my_module/apps.py ...
    my_module/frontend/index.js

Reading it never runs or unpacks anything: the files are checked in memory first.
"""

import hashlib
import re
import stat
import zipfile
from dataclasses import dataclass

from .manifest import MANIFEST_FILE, ManifestError, ModuleManifest, parse_manifest

MAX_FILES = 1000
MAX_SIZE = 20 * 1024 * 1024

MODULE_NAME = re.compile(r"[a-z][a-z0-9_]{0,49}")
_PATH = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*(/[A-Za-z0-9_][A-Za-z0-9_.-]*)+")
# Compiled code can't be reviewed, and it only fits one version of Python and one processor.
_COMPILED = (".pyc", ".pyo", ".pyd", ".so", ".dll", ".dylib")


class PackageError(ValueError):
    """The ZIP file isn't a module that can be installed."""


@dataclass(frozen=True)
class Package:
    name: str
    manifest: ModuleManifest
    # Content by path, with the folder of the module in front: "my_module/apps.py".
    files: dict[str, bytes]

    @property
    def hashes(self):
        return {path: hashlib.sha256(content).hexdigest() for path, content in self.files.items()}

    @property
    def digest(self):
        return package_digest(self.hashes)


def package_digest(hashes):
    """One hash for all files. The same as in a shell, next to the folder of the module:

        find my_module -type f | LC_ALL=C sort | xargs sha256sum | sha256sum
    """
    lines = "".join(f"{hashes[path]}  {path}\n" for path in sorted(hashes))
    return hashlib.sha256(lines.encode()).hexdigest()


def _check_path(path):
    if not _PATH.fullmatch(path) or len(path) > 200:
        raise PackageError(f"The path {path[:200]!r} is not allowed: one folder, and plain names inside of it.")
    if path.lower().endswith(_COMPILED) or "__pycache__" in path.split("/"):
        raise PackageError(f"{path!r} is compiled code. A module only contains sources.")


def read_package(file):
    """Read a ZIP file (path or file object). Raises PackageError."""
    files, seen, size = {}, set(), 0
    try:
        with zipfile.ZipFile(file) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_FILES:
                raise PackageError(f"It has more than {MAX_FILES} files.")
            for entry in entries:
                # Some tools don't store a file type, which reads as 0.
                kind = stat.S_IFMT(entry.external_attr >> 16)
                if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
                    raise PackageError(f"{entry.filename!r} is a link or a special file.")
                _check_path(f"{entry.filename}x" if entry.is_dir() else entry.filename)
                if entry.is_dir():
                    continue
                # Also refuses names that are the same on some file systems.
                if entry.filename.lower() in seen:
                    raise PackageError(f"{entry.filename!r} is there more than once.")
                seen.add(entry.filename.lower())
                # Not the size in the header: it can say anything.
                with archive.open(entry) as source:
                    content = source.read(MAX_SIZE - size + 1)
                size += len(content)
                if size > MAX_SIZE:
                    raise PackageError(f"It is larger than {MAX_SIZE // 1024 // 1024} MB when unpacked.")
                files[entry.filename] = content
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, OSError, ValueError) as error:
        if isinstance(error, PackageError):
            raise
        raise PackageError(f"The ZIP file can't be read: {error}") from None

    names = {path.split("/")[0] for path in files}
    if len(names) != 1:
        raise PackageError("It has to contain exactly one folder, named like the module.")
    name = names.pop()
    if not MODULE_NAME.fullmatch(name):
        raise PackageError(f"{name!r} is not a module name: lowercase letters, digits and underscores, at most 50.")
    for required in (MANIFEST_FILE, "__init__.py", "apps.py"):
        if f"{name}/{required}" not in files:
            raise PackageError(f"{required} is missing.")
    try:
        manifest = parse_manifest(name, files[f"{name}/{MANIFEST_FILE}"], external=True)
    except ManifestError as error:
        raise PackageError(str(error)) from None
    return Package(name=name, manifest=manifest, files=files)
