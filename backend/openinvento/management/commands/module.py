"""Install, remove and list external modules (see modules/external.py) on the command line.

    python manage.py module check my_module-1.0.0.zip
    python manage.py module install my_module-1.0.0.zip [--entry my_module-1.0.0.json]
    python manage.py module list
    python manage.py module remove my_module [--delete-data]

If a module stops OpenInvento from starting, EXTERNAL_MODULES=false in front of the command helps.
"""

import json

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from modules.catalog import CatalogError, abandon_new_modules, install_package
from modules.external import ModuleStore, get_external_modules, is_reserved
from modules.package import PackageError, read_package
from modules.signing import ENTRY, SignatureError, read_signed
from modules.trial import TrialError, try_module

RESTART = "Restart OpenInvento for this to take effect."


class Command(BaseCommand):
    help = "Installs, removes and lists external modules."
    # A broken module must not keep this command from removing it.
    requires_system_checks = ()

    def add_arguments(self, parser):
        actions = parser.add_subparsers(dest="action", required=True)
        check = actions.add_parser("check", help="Check a ZIP file and print its hash.")
        check.add_argument("file")
        install = actions.add_parser("install", help="Install a ZIP file, or update to it.")
        install.add_argument("file")
        install.add_argument("--entry", help="The signed entry of a catalog for this file (JSON).")
        remove = actions.add_parser("remove", help="Remove a module. Its data stays in the database.")
        remove.add_argument("name")
        remove.add_argument("--delete-data", action="store_true", help="Delete the tables of the module and its settings too.")
        actions.add_parser("list", help="List the installed external modules.")
        actions.add_parser("abandon", help="Used by the entrypoint after a failed start: leave the newly installed modules out.")
        trial = actions.add_parser("trial", help="Used by an installation, against a copy of the database.")
        trial.add_argument("name")

    def handle(self, *args, action, **options):
        self.store = ModuleStore(settings.EXTERNAL_MODULES_DIR)
        getattr(self, f"run_{action}")(**options)

    def read(self, file):
        try:
            package = read_package(file)
        except PackageError as error:
            raise CommandError(str(error)) from None
        if package.manifest.problem:
            raise CommandError(f"{package.name} can't run here. {package.manifest.problem.text}")
        if is_reserved(package.name, settings.CORE_APPS):
            raise CommandError(f"OpenInvento itself has something with the name {package.name!r}.")
        return package

    def run_check(self, file, **options):
        package = self.read(file)
        self.stdout.write(f"{package.name} {package.manifest.version}: {len(package.files)} files")
        self.stdout.write(f"{package.name}:sha256:{package.digest}")

    def run_install(self, file, entry, **options):
        package = self.read(file)
        name, version = package.name, package.manifest.version
        signed = self.read_entry(entry, package) if entry else None
        try:
            install_package(package, signed)
        except CatalogError as error:
            raise CommandError(f"{error.error.value[1]} {error.detail}") from None
        self.stdout.write(f"{name} {version} is installed. {RESTART}")
        if signed is None and (name, package.digest) not in settings.EXTERNAL_MODULES_ALLOWED:
            self.stdout.write("It isn't signed, so it only runs with this in the environment of OpenInvento:")
            self.stdout.write(f"EXTERNAL_MODULES_ALLOWED={name}:sha256:{package.digest}")

    def read_entry(self, path, package):
        try:
            with open(path, encoding="utf-8") as file:
                document = json.load(file)
            data = read_signed(ENTRY, document, settings.MODULE_CATALOG_KEYS)
        except SignatureError as error:
            raise CommandError(f"{path}: {error}") from None
        except (OSError, ValueError) as error:
            raise CommandError(f"{path} can't be read: {error}") from None
        if (data.get("name"), data.get("version"), data.get("files")) != (package.name, package.manifest.version, package.hashes):
            raise CommandError(f"{path} is for other files than {package.name} {package.manifest.version} has.")
        return document

    def run_remove(self, name, delete_data, **options):
        state = self.store.read_state()
        if name not in state:
            raise CommandError(f"There is no external module {name!r}.")
        if delete_data:
            self.delete_data(name)
        self.disable(name)
        with self.store.change_state() as state:
            del state[name]
        self.store.prune(name, keep=())
        self.stdout.write(f"{name} is removed{' together with its data' if delete_data else ', its data is kept'}. {RESTART}")

    def delete_data(self, name):
        from django.apps import apps

        from account_auth.models import ModuleSetting

        if not apps.is_installed(f"modules.{name}"):
            raise CommandError(f"{name} isn't loaded, so its tables can't be deleted. Remove it without --delete-data to keep them.")
        call_command("migrate", name, "zero", interactive=False, verbosity=0)
        ModuleSetting.objects.filter(module=name).delete()

    def disable(self, name):
        from account_auth.models import InstanceSettings

        instance = InstanceSettings.get_solo()
        if name in instance.enabled_modules:
            instance.enabled_modules = [other for other in instance.enabled_modules if other != name]
            instance.save(update_fields=("enabled_modules",))

    def run_trial(self, name, **options):
        try:
            try_module(name)
        except TrialError as error:
            raise CommandError(str(error)) from None

    def run_abandon(self, **options):
        names = abandon_new_modules()
        if not names:
            raise CommandError("No module was installed since the last start.")
        self.stdout.write(f"Starting without the modules that were just installed: {', '.join(names)}")

    def run_list(self, **options):
        modules = get_external_modules()
        for module in modules:
            state = f"not loaded: {module.problem.text}" if module.problem else "loaded"
            self.stdout.write(f"{module.name} {module.manifest.version}: {state}")
        if not modules:
            self.stdout.write("No external modules are installed.")
