"""Extension point: further columns in the entries.csv of the export of an inventory.

A module registers its columns in the ready() of its AppConfig, so the core doesn't have to know them. Every member can
export an inventory, so the module decides for each export whether the person may have its columns.
"""

from account_auth.models import InstanceSettings

# The core adds this column itself, see inventory/export_utils.py.
RESERVED = {"image_archive_file"}

# {module name: (columns, provider)}
_registered = {}


def register_export_columns(module_name, columns, provider):
    """Add columns to entries.csv.

    provider(user, inventory) returns {entry id: {column: value}}, without the entries that have no values. It returns
    None if this user may not have the columns; the file then looks as if the module weren't there. It is only called
    while the module is enabled. Neither the core nor another module can have a column of the same name.
    """
    if RESERVED & set(columns):
        raise ValueError(f"Module {module_name!r} can't export a column of the core.")
    for other, (taken, _) in _registered.items():
        if other != module_name and set(taken) & set(columns):
            raise ValueError(f"Module {module_name!r} can't export the columns of module {other!r}.")
    _registered[module_name] = (tuple(columns), provider)


def export_columns(user, inventory):
    """The further columns for this user, as {column: {entry id: value}}. None at all without a user."""
    if user is None or not _registered:
        return {}
    enabled = InstanceSettings.get_solo().enabled_modules
    found = {}
    for module_name, (columns, provider) in _registered.items():
        if module_name not in enabled:
            continue
        values = provider(user, inventory)
        if values is not None:
            for column in columns:
                found[column] = {entry_id: row[column] for entry_id, row in values.items() if column in row}
    return found
