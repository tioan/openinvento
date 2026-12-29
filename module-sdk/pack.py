#!/usr/bin/env python3
"""Builds the ZIP file of an external module and prints its hash. The same source always gives the same hash.

    python3 module-sdk/pack.py module-sdk/example [--out dist]

The directory holds the folder with the backend, named like the module, and frontend/index.ts if it has a frontend.
Needs Python 3.12 or later without further packages, and for a frontend `pnpm install` in frontend/ before.
"""

import argparse
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

SDK = Path(__file__).resolve().parent
FRONTEND = SDK.parent / "frontend"
sys.path.insert(0, str(SDK.parent / "backend"))
sys.dont_write_bytecode = True

from modules.package import PackageError, read_package  # noqa: E402

LEFT_OUT = {"__pycache__", ".DS_Store"}


def build_frontend(source, out):
    vite = FRONTEND / "node_modules" / ".bin" / "vite"
    if not vite.exists():
        sys.exit("Run pnpm install in frontend/ first.")
    build = subprocess.run(
        [str(vite), "build", "--config", "module.vite.config.ts", "--logLevel", "warn"], cwd=FRONTEND, check=False,
        env=os.environ | {"MODULE_DIR": str(source), "MODULE_OUT": str(out)},
    )
    if build.returncode:
        sys.exit("The frontend could not be built.")


def files_below(directory):
    return {
        path.relative_to(directory).as_posix(): path for path in directory.rglob("*")
        if path.is_file() and not LEFT_OUT & set(path.relative_to(directory).parts)
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", type=Path)
    parser.add_argument("--out", type=Path, default=Path("dist"))
    options = parser.parse_args()
    source = options.source.resolve()
    folders = [path.parent for path in source.glob("*/module.json")]
    if len(folders) != 1:
        sys.exit(f"{source} has to contain exactly one folder with a module.json.")
    folder = folders[0]
    options.out.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as temporary:
        files = files_below(folder)
        if (source / "frontend" / "index.ts").exists():
            build_frontend(source, Path(temporary) / "frontend")
            files |= {f"frontend/{path}": file for path, file in files_below(Path(temporary) / "frontend").items()}
        target = Path(temporary) / "module.zip"
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            for path, file in sorted(files.items()):
                # A fixed date and mode, because they would change the file.
                entry = zipfile.ZipInfo(f"{folder.name}/{path}", (1980, 1, 1, 0, 0, 0))
                entry.compress_type, entry.external_attr, entry.create_system = zipfile.ZIP_DEFLATED, 0o100644 << 16, 3
                archive.writestr(entry, file.read_bytes())
        try:
            package = read_package(target)
        except PackageError as error:
            sys.exit(f"The module can't be installed: {error}")
        result = options.out / f"{package.name}-{package.manifest.version}.zip"
        result.write_bytes(target.read_bytes())
    print(result)
    print(f"{package.name}:sha256:{package.digest}")


if __name__ == "__main__":
    main()
