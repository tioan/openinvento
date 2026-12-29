"""Settings of modules: typed fields in module.json, stored by core.

A simple module needs no model, API or form of its own. It lists its settings in module.json, for the whole
instance or for each inventory. Core draws the form, checks the values and stores them; the module reads them:

    from modules.module_settings import get_module_setting

    get_module_setting("<module>", "keep_days")
    get_module_setting("<module>", "public_default", inventory=inventory)

A secret is stored encrypted and never sent to the frontend again, only whether there is one.
"""

from cryptography.fernet import InvalidToken

from third_party_providers.secrets import decrypt_secret, encrypt_secret

from .manifest import is_number
from .registry import get_available_modules


def get_setting_fields(module_name, scope):
    """The settings a module has for the scope "instance" or "inventory", or () if there is no such module."""
    for module in get_available_modules():
        if module.name == module_name:
            return module.manifest.settings_for(scope)
    return ()


def _stored(module_name, inventory):
    from account_auth.models import ModuleSetting

    return ModuleSetting.objects.filter(module=module_name, inventory=inventory)


def _read(field, stored):
    """The value of a setting. A stored one that doesn't fit any more, after an update, counts as not set."""
    if stored is None:
        return field.default
    if field.type == "secret":
        try:
            return decrypt_secret(stored)
        except (InvalidToken, AttributeError, UnicodeEncodeError):
            # SECRET_KEY has changed since, or the setting had another type before.
            return None
    return stored if field.accepts(stored) else field.default


def get_module_setting(module_name, key, inventory=None):
    """The value of a setting, or its default. Raises LookupError for one that isn't in module.json."""
    scope = "inventory" if inventory is not None else "instance"
    for field in get_setting_fields(module_name, scope):
        if field.key == key:
            return _read(field, _stored(module_name, inventory).filter(key=key).values_list("value", flat=True).first())
    raise LookupError(f"The module {module_name!r} has no setting {key!r} for the {scope}.")


def describe_settings(module_name, fields, inventory=None):
    """The settings with their values for the form. Of a secret, only whether there is one."""
    stored = dict(_stored(module_name, inventory).values_list("key", "value"))
    described = []
    for field in fields:
        value = _read(field, stored.get(field.key))
        details = {
            "key": field.key, "label": field.label, "description": field.description, "type": field.type,
            "options": [{"value": option, "label": label} for option, label in field.options],
            "min": field.min, "max": field.max,
        }
        if field.type == "secret":
            details |= {"has_value": bool(value), "needs_value": field.key in stored and not value}
        else:
            details["value"] = value
        described.append(details)
    return described


def clean_value(field, value):
    """The value to store, or None to go back to the default. Raises ValueError if it doesn't fit."""
    if value is None or (value == "" and field.type != "select"):
        return None
    if field.type == "number" and is_number(value) and float(value).is_integer():
        value = int(value)
    if not field.accepts(value):
        raise ValueError
    return encrypt_secret(value) if field.type == "secret" else value


def store_values(module_name, values, inventory=None):
    """Store values that clean_value() returned, by key."""
    from account_auth.models import ModuleSetting

    for key, value in values.items():
        if value is None:
            _stored(module_name, inventory).filter(key=key).delete()
        else:
            ModuleSetting.objects.update_or_create(
                module=module_name, inventory=inventory, key=key, defaults={"value": value},
            )
