"""System checks: only modules that list "public-page" in their module.json may have anonymous views.

An administrator decides whether to enable a module from what the instance settings show, and
"public-page" is shown as a warning there. So a module that serves pages or data to people who
aren't signed in has to say so, and this check makes sure it does. The same goes for "notify" and modules that
register kinds of notifications.

Views of external modules also have to say which role they need. For the modules in this repository, a test does more
than that (account_auth/tests/tests_role_routes.py).

Another check warns about modules that can't run here (see contract.py and external.py). The last one is about the
foreign keys of external modules, whose tables stay when they aren't loaded.
"""

from importlib import import_module

from django.apps import apps
from django.conf import settings
from django.core import checks
from django.db import models
from django.db.models.deletion import DatabaseOnDelete
from django.urls import URLPattern, URLResolver, include
from rest_framework.permissions import (
    AND,
    OR,
    DjangoModelPermissions,
    DjangoModelPermissionsOrAnonReadOnly,
    DjangoObjectPermissions,
    IsAdminUser,
    IsAuthenticated,
    OperandHolder,
)
from rest_framework.views import APIView

from account_auth.role_views import InventoryAccessMixin
from account_auth.roles import ACTIONS, SPECIAL_ACTIONS

# Permission classes that refuse anonymous requests. Anything else, also a module's own permission
# class or a subclass of these, may let them through as far as the check can tell, so a view lists
# one of these next to it.
_LOGIN_REQUIRED = (IsAuthenticated, IsAdminUser, DjangoModelPermissions, DjangoObjectPermissions)


def _walk(patterns, prefix=""):
    """Yield (route, view callback) for every URL pattern, also inside include()."""
    for pattern in patterns:
        if isinstance(pattern, URLResolver):
            yield from _walk(pattern.url_patterns, prefix + str(pattern.pattern))
        elif isinstance(pattern, URLPattern):
            yield prefix + str(pattern.pattern), pattern.callback


def _anonymous_permission(permission):
    """Return why a permission may let anonymous requests through, or None if it refuses them.

    Combinations (A | B, A & B) are followed. A negation (~A), or anything else the check doesn't
    know, may let them through.
    """
    if isinstance(permission, OperandHolder):
        first, second = _anonymous_permission(permission.op1_class), _anonymous_permission(permission.op2_class)
        if permission.operator_class is OR:
            return first or second
        if permission.operator_class is AND:
            return first and second and f"{first} & {second}"
    if isinstance(permission, type):
        # Checked first: it inherits from DjangoModelPermissions but lets anonymous requests read.
        if issubclass(permission, DjangoModelPermissionsOrAnonReadOnly):
            return permission.__name__
        # Only the built-in classes themselves: a subclass may override has_permission().
        if permission in _LOGIN_REQUIRED:
            return None
        return permission.__name__
    return f"{type(permission).__name__}, which the check can't follow"


def anonymous_reason(callback):
    """Return why a view can be opened without signing in, or None if it can't.

    DRF views are judged by their permission classes, as given to as_view() or set on the class;
    all of them must allow a request, so one that refuses anonymous requests is enough. Views that
    override get_permissions() and plain Django views can't be judged, so they count as anonymous.
    """
    view_class = getattr(callback, "cls", None)
    if view_class is None:
        return "is not a Django REST framework view, so the check can't tell whether it needs a login"
    initkwargs = getattr(callback, "initkwargs", None) or {}
    if view_class.get_permissions is not APIView.get_permissions or "get_permissions" in initkwargs:
        return "chooses its permissions in get_permissions(), which the check can't follow"
    if "permission_classes" in initkwargs:
        permissions = tuple(initkwargs["permission_classes"])
    else:
        permissions = tuple(getattr(view_class, "permission_classes", ()))
    if not permissions:
        return "has no permission classes"
    reasons = [_anonymous_permission(permission) for permission in permissions]
    if all(reasons):
        return f"has no permission that refuses anonymous requests ({', '.join(reasons)})"
    return None


def _views(module):
    patterns, _app_name, _namespace = include(module.urlconf)
    if not isinstance(patterns, (list, tuple)):
        patterns = getattr(patterns, "urlpatterns", [])
    return _walk(patterns)


def check_module(module):
    """Return the check errors for one module."""
    if module.urlpatterns is None or "public-page" in module.manifest.uses:
        return []
    errors = []
    for route, callback in _views(module):
        reason = anonymous_reason(callback)
        if reason:
            errors.append(checks.Error(
                f"Module {module.name!r}: the view for /api/{module.url_prefix}{route} {reason}.",
                hint=(
                    f"Add one of {', '.join(cls.__name__ for cls in _LOGIN_REQUIRED)} to its permission_classes, "
                    'or add "public-page" to "uses" in the module\'s module.json.'
                ),
                obj=module.app_config,
                id="modules.E001",
            ))
    return errors


@checks.register(checks.Tags.security, checks.Tags.urls)
def check_anonymous_module_views(app_configs=None, **kwargs):
    from modules.registry import get_available_modules

    # The checks run in any order. This leaves out external modules whose URLs can't be imported.
    import_module(settings.ROOT_URLCONF)
    return [error for module in get_available_modules() for error in check_module(module)]


def undeclared_role(callback):
    """Return why it is unknown which role a view needs, or None."""
    view_class = getattr(callback, "cls", None) or getattr(callback, "view_class", None)
    if getattr(view_class or callback, "without_role", None):
        return None
    if view_class is None or not issubclass(view_class, InventoryAccessMixin):
        return "doesn't ask for the role of the user"
    declared = view_class.required_action
    if not declared:
        return "doesn't say which role it needs"
    unknown = {*(declared.values() if isinstance(declared, dict) else [declared])} - {*ACTIONS, *SPECIAL_ACTIONS}
    return f"needs an action that doesn't exist: {', '.join(sorted(map(str, unknown)))}" if unknown else None


def check_module_roles(module):
    """Return the check errors for the views of one module that don't declare what they need."""
    if module.urlpatterns is None:
        return []
    return [
        checks.Error(
            f"Module {module.name!r}: the view for /api/{module.url_prefix}{route} {reason}.",
            hint=(
                "Use InventoryAccessMixin and set required_action, or set without_role to the reason why the view "
                "needs no role. See modules/README.md, Roles of the members."
            ),
            obj=module.app_config,
            id="modules.E005",
        )
        for route, callback in _views(module) if (reason := undeclared_role(callback))
    ]


@checks.register(checks.Tags.security, checks.Tags.urls)
def check_external_module_roles(app_configs=None, **kwargs):
    from modules.registry import get_available_modules

    # As above: otherwise a module whose URLs can't be imported would stop the check.
    import_module(settings.ROOT_URLCONF)
    return [error for module in get_available_modules() if module.external for error in check_module_roles(module)]


def check_module_kinds(module, kinds):
    """Return the check errors for the notification kinds of one module."""
    if "notify" in module.manifest.uses:
        return []
    return [
        checks.Error(
            f"Module {module.name!r} registers the notification kind {kind.kind!r}.",
            hint='Add "notify" to "uses" in the module\'s module.json.',
            obj=module.app_config,
            id="modules.E002",
        )
        for kind in kinds if kind.module == module.name
    ]


@checks.register(checks.Tags.compatibility)
def check_module_notification_kinds(app_configs=None, **kwargs):
    from modules.notify import get_notification_kinds
    from modules.registry import get_available_modules

    kinds = get_notification_kinds()
    return [error for module in get_available_modules() for error in check_module_kinds(module, kinds)]


@checks.register(checks.Tags.compatibility)
def check_incompatible_modules(app_configs=None, **kwargs):
    """Only a warning: the instance runs without these modules."""
    from modules.registry import get_incompatible_modules

    # As above: otherwise a module whose URLs can't be imported would be missing.
    import_module(settings.ROOT_URLCONF)
    return [
        checks.Warning(
            f"Module {module.name!r} is not loaded. {module.manifest.problem.text}",
            hint=(
                "See the instance settings, or run: manage.py module list" if module.external
                else "Install a version of the module that fits this version of OpenInvento."
            ),
            id="modules.W001",
        )
        for module in get_incompatible_modules()
    ]


def _foreign_keys(model):
    return [field for field in model._meta.local_fields if isinstance(field, models.ForeignKey)]


def _deleted_by_database(model):
    """Whether the database deletes rows of a model without Django noticing."""
    return any(field.remote_field.on_delete is models.DB_CASCADE for field in _foreign_keys(model))


def check_foreign_keys(module_name, module_models, where=""):
    """Return the check errors for foreign keys that get in the way while the module isn't loaded.

    Its tables stay then, but Django doesn't know them. If their rows point to something of core with a constraint,
    deleting that would fail, for example an inventory. So the database has to take care of these rows itself, and of
    everything in the module that belongs to them.
    """
    errors = []
    for model in module_models:
        for field in _foreign_keys(model):
            target, on_delete = field.remote_field.model, field.remote_field.on_delete
            outside = target._meta.app_label != model._meta.app_label
            if on_delete in (models.DB_CASCADE, models.DB_SET_NULL):
                continue
            if not outside and not _deleted_by_database(target):
                continue
            name = f"{model._meta.object_name}.{field.name}"
            reason = "a model outside of the module" if outside else "a model whose rows the database deletes"
            errors.append(checks.Error(
                f"Module {module_name!r}: {name} points to {reason} ({target._meta.label}){where}.",
                hint=(
                    "Use on_delete=models.DB_CASCADE or models.DB_SET_NULL. A ManyToManyField needs a model of its own "
                    "for that, given as through."
                ),
                obj=f"modules.{module_name}",
                id="modules.E003",
            ))
    return errors


def check_python_references(all_models, external_labels):
    """The harmful half of Django's fields.E323, which is silenced while external modules are loaded (settings.py).

    Rows that the database deletes must not have others that only Django would delete.
    """
    return [
        checks.Error(
            f"{field} leaves deleting to Django, but the database deletes rows of {field.remote_field.model._meta.label}.",
            hint="Use either database or Python on_delete variants uniformly from there on.",
            obj=field,
            id="modules.E004",
        )
        for model in all_models if model._meta.app_label not in external_labels
        for field in _foreign_keys(model)
        if not isinstance(field.remote_field.on_delete, DatabaseOnDelete) and _deleted_by_database(field.remote_field.model)
    ]


@checks.register(checks.Tags.models)
def check_external_modules(app_configs=None, **kwargs):
    from django.db.migrations.loader import MigrationLoader

    from modules.registry import get_available_modules

    names = [module.name for module in get_available_modules() if module.external and apps.is_installed(f"modules.{module.name}")]
    if not names:
        return []
    loader = MigrationLoader(None, ignore_no_migrations=True)
    # What the migrations create counts, and it can differ from the models.
    state = loader.project_state().apps
    errors = check_python_references(apps.get_models(include_auto_created=True), names)
    for name in names:
        installed = [model for model in apps.get_models(include_auto_created=True) if model._meta.app_label == name]
        migrated = [model for model in state.get_models(include_auto_created=True) if model._meta.app_label == name]
        errors += check_foreign_keys(name, installed) or check_foreign_keys(name, migrated, " in its migrations")
    return errors
