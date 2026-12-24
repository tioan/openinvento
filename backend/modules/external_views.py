"""API for administrators to install, update and remove external modules, see catalog.py."""

import os
import signal

from django.conf import settings
from rest_framework.authentication import SessionAuthentication
from rest_framework.response import Response
from rest_framework.views import APIView

from account_auth.permissions import IsInstanceAdmin
from openinvento.api_errors import ApiError, api_error, invalid_parameter

from . import catalog
from .external import ModuleStore, get_external_module, get_external_modules, newer_than


class ExternalModuleView(APIView):
    """Only for administrators who are signed in, never with an API key: this decides which code runs."""

    authentication_classes = (SessionAuthentication,)
    permission_classes = (IsInstanceAdmin,)

    def handle_exception(self, exc):
        if isinstance(exc, catalog.CatalogError):
            exc = api_error(exc.error, detail=exc.detail or None)
        return super().handle_exception(exc)


def _state():
    return ModuleStore(settings.EXTERNAL_MODULES_DIR).read_state()


def describe_installed():
    """The external modules that are installed or still run until the next start."""
    state = _state()
    running = {module.name: module.manifest.version for module in get_external_modules()}
    return [
        {
            "name": name,
            # None: removed, but still running.
            "version": state[name]["version"] if name in state else None,
            # None: installed, but not running yet.
            "running_version": running.get(name),
            "withdrawn": catalog.withdrawn_reason(name, state[name]["version"]) if name in state else None,
        }
        for name in sorted({*state, *running})
    ]


class ExternalModulesView(ExternalModuleView):
    """What is installed, whether there is a catalog, and how the last installation went."""

    def get(self, request):
        installed = describe_installed()
        return Response({
            "catalog": catalog.is_configured(),
            "installed": installed,
            # Changes only take effect with the next start, because Django can't add or remove apps while it runs.
            "restart_needed": any(
                module["version"] != module["running_version"] or catalog.starts_again(module["name"]) for module in installed
            ),
            "job": catalog.job_status(),
            # Changes with every start. None if docker/entrypoint.sh didn't start this process: then it can't restart either.
            "start": os.environ.get("ENTRYPOINT_START"),
        })


class RestartView(ExternalModuleView):
    """Makes docker/entrypoint.sh start everything again, inside the running container."""

    def post(self, request):
        process = os.environ.get("ENTRYPOINT_PID")
        if not process:
            raise api_error(ApiError.MODULE_RESTART_UNAVAILABLE)
        if (catalog.job_status() or {}).get("state") == "running":
            raise api_error(ApiError.MODULE_BUSY)
        # It lets running requests finish, so this answer still arrives.
        os.kill(int(process), signal.SIGUSR2)
        return Response(status=202)


def describe_entry(entry, installed_version):
    manifest, problem = entry.manifest, entry.manifest.problem
    running = get_external_module(entry.name)
    known = running.manifest.uses if running and not running.problem else ()
    is_update = bool(installed_version) and newer_than(entry.version, installed_version)
    return {
        "name": entry.name,
        "label": manifest.name,
        "description": manifest.description,
        "version": entry.version,
        "license": manifest.license,
        "source": manifest.source,
        "uses": list(manifest.uses),
        # What an update can do that the running version can't.
        "new_uses": [use for use in manifest.uses if use not in known] if is_update else [],
        "problem": {"code": problem.code, "missing": list(problem.missing)} if problem else None,
        "installed_version": installed_version,
        "is_update": is_update,
        # The same version, because the installed one isn't loaded.
        "is_repair": (
            entry.version == installed_version
            and catalog.needs_reinstallation(entry.name, entry.version) and not catalog.starts_again(entry.name)
        ),
    }


class ModuleCatalogView(ExternalModuleView):
    """The newest version of each module in the catalog that runs here, or the newest one with the reason why it doesn't."""

    def get(self, request):
        loaded = catalog.load_catalog()
        state = _state()
        modules = []
        for name in sorted({entry.name for entry in loaded.entries}):
            versions = loaded.versions(name)
            if versions:
                entry = next((entry for entry in versions if not entry.manifest.problem), versions[0])
                modules.append(describe_entry(entry, state[name]["version"] if name in state else None))
        return Response({"modules": modules, "created": loaded.created})

    def post(self, request):
        """Install or update. The answer comes at once, the rest happens in the background."""
        data = request.data if isinstance(request.data, dict) else {}
        for key in ("name", "version"):
            if not isinstance(data.get(key), str):
                raise invalid_parameter(key)
        return Response(catalog.start_installation(data["name"], data["version"]), status=202)


class InstalledModuleView(ExternalModuleView):
    def delete(self, request, name):
        """Remove a module. With ?delete_data=true its tables and settings go too."""
        catalog.remove_module(name, delete_data=request.query_params.get("delete_data") == "true")
        return Response(status=204)
