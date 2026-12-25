"""Discovery and URL registration for optional Django modules: the ones in this directory and external ones."""

import logging
import re
from dataclasses import dataclass
from importlib import import_module
from importlib.util import find_spec
from pathlib import Path

from .external import get_external_module, get_external_modules
from .manifest import ModuleManifest, load_manifest

logger = logging.getLogger(__name__)

_MODULE_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
_MODULE_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class EnabledModule:
    name: str
    app_config: str
    url_prefix: str
    urlconf: str
    urlpatterns: object | None
    manifest: ModuleManifest
    # From outside of this repository, see external.py. Also one that is only linked into this directory for
    # development, which is loaded like the others here.
    external: bool = False


@dataclass(frozen=True)
class IncompatibleModule:
    """A module that can't run here: it was written for another version of the module API (see contract.py), or it is
    an external one that may not run (see external.py). None of its code is loaded."""

    name: str
    manifest: ModuleManifest
    external: bool = False


def _is_built_in(name):
    return (_MODULE_DIR / name / "apps.py").is_file()


def _external(name):
    """The installed external module with this name, or None. One in this directory comes first."""
    return None if _is_built_in(name) else get_external_module(name)


def _load_manifest(name):
    if not _MODULE_NAME.fullmatch(name):
        raise ValueError(f"Invalid module name {name!r}.")
    external = _external(name)
    if external:
        return external.manifest
    package = f"modules.{name}"
    spec = find_spec(package)
    if spec is None:
        raise ValueError(
            f"Module {name!r} is enabled but no {package!r} package exists."
        )
    return load_manifest(name, next(iter(spec.submodule_search_locations)))


def _describe_module(name, manifest, external=False):
    """Import the apps.py of a module and read what it says about itself."""
    package = f"modules.{name}"
    config_module = import_module(f"{package}.apps")
    configs = [
        value
        for value in vars(config_module).values()
        if isinstance(value, type)
        and value.__module__ == config_module.__name__
        and value.__name__.endswith("Config")
    ]
    if len(configs) != 1:
        raise ValueError(
            f"Module {name!r} must define exactly one AppConfig class in apps.py."
        )

    config = configs[0]
    urlconf = getattr(config, "urlconf", f"{package}.urls")
    try:
        has_urls = find_spec(urlconf) is not None
    except ModuleNotFoundError:
        if not external:
            raise
        has_urls = False
    prefix = getattr(config, "url_prefix", name.strip("/") + "/").strip("/")
    if external:
        # Nobody has checked these against the names and addresses that core uses, in this version or a later one.
        if getattr(config, "name", None) != package or getattr(config, "label", name) != name or "url_prefix" in vars(config):
            raise ValueError(f"Module {name!r} must have the app name {package!r} and no other label or url_prefix.")
        prefix = f"external/{name}"
    if not prefix:
        raise ValueError(
            f"Module {name!r} must define a non-empty url_prefix attribute in its AppConfig."
        )
    return EnabledModule(
        name=name,
        app_config=f"{config.__module__}.{config.__name__}",
        url_prefix=f"{prefix}/",
        urlconf=urlconf,
        urlpatterns=[] if has_urls else None,
        manifest=manifest,
        external=external,
    )


def get_enabled_modules(names=None):
    """Return enabled modules, rejecting misspelled or unavailable names.

    Modules that can't run here are left out, so that an update of OpenInvento or a broken external module
    doesn't stop the start. A system check names them.
    """
    if names is None:
        from django.conf import settings

        names = getattr(settings, "DEFAULT_ENABLED_MODULES", ())
        if names and isinstance(names[0], EnabledModule):
            return tuple(names)

    modules = []
    for name in names:
        # Before apps.py, so a broken manifest is reported without running the module's code.
        manifest = _load_manifest(name)
        if manifest.problem:
            continue

        external = _external(name)
        if external is None:
            modules.append(_describe_module(name, manifest, external=bool(manifest.version)))
            continue
        try:
            module = _describe_module(name, manifest, external=True)
        # A module that can't be imported must not stop the start, whatever it raises.
        except (Exception, SystemExit):
            logger.exception("The external module %r can't be imported", name)
            external.fail("import_failed")
        else:
            modules.append(module)

    return tuple(modules)


def _module_names():
    built_in = {
        child.name for child in _MODULE_DIR.iterdir()
        if child.is_dir() and _MODULE_NAME.fullmatch(child.name)
        and (child / "apps.py").is_file()
    }
    return sorted(built_in | {module.name for module in get_external_modules()})


def get_available_modules():
    """Return all discoverable module packages that can run here, whether currently enabled or not."""
    return get_enabled_modules(_module_names())


def get_incompatible_modules():
    """Return the modules that can't run here, each with the reason in its manifest."""
    modules = (
        IncompatibleModule(name=name, manifest=_load_manifest(name), external=_external(name) is not None)
        for name in _module_names()
    )
    return tuple(module for module in modules if module.manifest.problem)


def include_urls(module):
    """The URLs of a module for urls.py, or None for an external one whose URLs can't be imported."""
    from django.urls import include

    installed = _external(module.name)
    if installed is None:
        return include(module.urlconf)
    try:
        return include(module.urlconf)
    except (Exception, SystemExit):
        logger.exception("The URLs of the external module %r can't be imported", module.name)
        installed.fail("import_failed")
        return None
