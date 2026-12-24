"""Try a new external module before it is used: in a process of its own, against a copy of the database.

An exception while Django loads the models of a module, or in its migrations, stops the start of the whole instance.
So everything that happens at the next start happens here first. If it fails, nothing has changed.
"""

import os
import shutil
import subprocess  # nosec B404
import sys
import tempfile
from pathlib import Path

from django.conf import settings

from .external import ModuleStore

TIME_LIMIT = 600


class TrialError(Exception):
    """The module doesn't run here. The text is what the process has said about it."""


def _reason(output):
    """The end of the output, which has the error. Without the secrets a traceback could never show anyway."""
    lines = [line for line in output.strip().splitlines() if line.strip()]
    return "\n".join(lines[-15:])[-3000:]


def run_trial(package, entry=None):
    """Start OpenInvento with this package next to the modules that are installed. Raises TrialError."""
    from openinvento.backup import copy_database

    store = ModuleStore(settings.EXTERNAL_MODULES_DIR)
    store.root.mkdir(parents=True, exist_ok=True)
    # In the data directory, because /tmp can be small or in memory. The backup leaves it out.
    with tempfile.TemporaryDirectory(dir=store.root, prefix=".trial-") as directory:
        data = Path(directory)
        copy_database(data / "db.sqlite3")
        trial = ModuleStore(data / "modules")
        with trial.change_state() as state:
            for name, installed in store.read_state().items():
                source = store.directory(name, installed["version"])
                if name != package.name and source.is_dir():
                    shutil.copytree(source, trial.directory(name, installed["version"]), symlinks=True)
                    state[name] = {"version": installed["version"]}
            trial.add(package, entry)
            state[package.name] = {"version": package.manifest.version}
        allowed = [os.getenv("EXTERNAL_MODULES_ALLOWED", "")]
        if entry is None:
            # Whether it may run later is decided at the start. Here, somebody with access to the server tries it.
            allowed.append(f"{package.name}:sha256:{package.digest}")
        environment = os.environ | {
            "DATA_DIRECTORY": str(data), "DATABASE_PATH": str(data / "db.sqlite3"), "CACHE_DIR": str(data / "cache"),
            "EXTERNAL_MODULES": "true", "EXTERNAL_MODULES_ALLOWED": ",".join(filter(None, allowed)),
            "PYTHONDONTWRITEBYTECODE": "1", "PYTHON_COLORS": "0",
        }
        try:
            result = subprocess.run(  # nosec B603 - fixed arguments, and the name of a module is only letters, digits and _
                [sys.executable, "manage.py", "module", "trial", package.name],
                cwd=settings.BASE_DIR, env=environment, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                timeout=TIME_LIMIT, check=False,
            )
        except subprocess.TimeoutExpired:
            raise TrialError(f"It took longer than {TIME_LIMIT} seconds.") from None
        if result.returncode:
            # The paths of the copy mean nothing to anybody.
            raise TrialError(_reason(result.stdout.replace(str(data), "")) or f"It ended with code {result.returncode}.")


def try_module(name):
    """What the process does: everything of a start that needs the module. Raises whatever goes wrong."""
    from django.core.management import call_command
    from django.urls import get_resolver

    from .external import get_external_module

    def check_problem():
        module = get_external_module(name)
        if module is None or module.problem:
            raise TrialError(module.problem.text if module else "It was not found.")

    check_problem()
    # Loads the URLs of all modules too, which can fail on its own.
    len(get_resolver().url_patterns)
    check_problem()
    call_command("check", fail_level="ERROR")
    call_command("migrate", interactive=False, verbosity=0)
