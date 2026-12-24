"""The module.json manifest of an optional module.

Every module has a module.json next to its apps.py. It says what the module is called, what it does
and which extension points it uses, so the instance settings can show this before an administrator
enables the module, and so it can be read and checked without running the module's code:

    {
        "name": "Public page",
        "description": "Shows a contact page to people who scan a label without signing in.",
        "uses": ["entry-card", "public-page"],
        "settings": {
            "inventory": [{"key": "show_name", "label": "Show the name of the entry", "type": "bool", "default": true}]
        }
    }

name and description are English. The frontend shows translations from its locale files
(modules.<name>.name and modules.<name>.description) and falls back to these texts.
"settings" is optional: see modules/module_settings.py.

"api" and "requires" are for modules from outside of this repository, see contract.py.
"""

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

from .contract import ContractProblem, find_problem

MANIFEST_FILE = "module.json"

# The extension points a module can use. The instance settings show a fixed, translated sentence for
# each one (settings.admin.modules.uses.<value> in the frontend locale files).
USES = (
    # A card in the entry-details slot on the pages of articles, boxes, shelves and areas.
    "entry-card",
    # A card in the dashboard slot, for the selected inventory.
    "dashboard-card",
    # Its own page in the app, with an entry in the sidebar.
    "page",
    # A page in the per-inventory settings menu.
    "setting-page",
    # A page in the personal settings of each user.
    "user-setting-page",
    # Actions for the entries that somebody selected in a list.
    "list-actions",
    # Buttons for an entry whose label was scanned.
    "scan-actions",
    # Pages or API endpoints that people can open without signing in.
    "public-page",
    # Creates notifications of its own kinds.
    "notify",
    # Sends data from the instance to other servers.
    "outbound",
)

# Who a setting is for: the whole instance (administrators change it) or one inventory (its members do).
SETTING_SCOPES = ("instance", "inventory")
SETTING_TYPES = ("string", "secret", "bool", "number", "select")
MAX_TEXT = 1000

_KEYS = {"name", "description", "uses", "settings", "api", "requires"}
_SETTING_KEY = re.compile(r"^[a-z][a-z0-9_]{0,49}$")
_SETTING_KEYS = {"key", "label", "description", "type", "default", "options", "min", "max"}


class ManifestError(ValueError):
    """A module.json that is missing or invalid. Stops the start, naming the module and the problem."""


@dataclass(frozen=True)
class SettingField:
    """One typed setting of a module. The frontend draws the form from this."""

    key: str
    label: str
    type: str
    description: str = ""
    # None for a text, secret, number or choice without a default.
    default: object = None
    # Of a select: pairs of value and English label.
    options: tuple[tuple[str, str], ...] = ()
    # Of a number.
    min: float | None = None
    max: float | None = None

    def accepts(self, value):
        """Whether this is a value the setting can have."""
        if self.type == "bool":
            return isinstance(value, bool)
        if self.type == "number":
            return (
                is_number(value)
                and (self.min is None or value >= self.min) and (self.max is None or value <= self.max)
            )
        if self.type == "select":
            return isinstance(value, str) and value in dict(self.options)
        return isinstance(value, str) and len(value) <= MAX_TEXT


@dataclass(frozen=True)
class ModuleManifest:
    name: str
    description: str
    uses: tuple[str, ...]
    # Why this version of OpenInvento can't run the module, or None. Such a module isn't loaded.
    problem: ContractProblem | None = None
    instance_settings: tuple[SettingField, ...] = ()
    inventory_settings: tuple[SettingField, ...] = ()

    def settings_for(self, scope):
        return self.instance_settings if scope == "instance" else self.inventory_settings


def is_number(value):
    # In Python, True is an int as well.
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_text(value):
    return isinstance(value, str) and bool(value.strip())


def _setting_field(data, fail):
    """Read one entry of "settings". fail(problem) raises."""
    if not isinstance(data, dict) or not isinstance(data.get("key"), str) or not _SETTING_KEY.fullmatch(data["key"]):
        fail('has a setting without a valid "key" (lowercase letters, digits and underscores).')
    key = data["key"]
    unknown = sorted(set(data) - _SETTING_KEYS)
    if unknown:
        fail(f"has unknown keys in the setting {key!r}: {', '.join(unknown)}. Allowed: {', '.join(sorted(_SETTING_KEYS))}.")
    if not _is_text(data.get("label")):
        fail(f'needs a "label" for the setting {key!r}: a non-empty English text.')
    if not isinstance(data.get("description", ""), str):
        fail(f'has a "description" of the setting {key!r} that is not a text.')
    kind = data.get("type")
    if kind not in SETTING_TYPES:
        fail(f"has an unknown type for the setting {key!r}. Allowed: {', '.join(SETTING_TYPES)}.")

    options = data.get("options", [])
    if ("options" in data) != (kind == "select"):
        fail(f'needs "options" for the setting {key!r} if it is a select, and only then.')
    if kind == "select" and not (
        isinstance(options, list) and options
        and all(isinstance(o, dict) and set(o) == {"value", "label"} and all(map(_is_text, o.values())) for o in options)
        and len({o["value"] for o in options}) == len(options)
    ):
        fail(f'needs "options" for the setting {key!r}: a list of objects with a different "value" and a "label" each.')

    limits = [data[name] for name in ("min", "max") if name in data]
    if limits and (kind != "number" or not all(map(is_number, limits)) or limits != sorted(limits)):
        fail(f'has a wrong "min" or "max" for the setting {key!r}: both are for numbers only, and min is not above max.')

    field = SettingField(
        key=key, label=data["label"].strip(), type=kind, description=data.get("description", "").strip(),
        default=data.get("default", False if kind == "bool" else None),
        options=tuple((option["value"], option["label"]) for option in options),
        min=data.get("min"), max=data.get("max"),
    )
    if "default" in data and (kind == "secret" or not field.accepts(field.default)):
        fail(f'has a wrong "default" for the setting {key!r}: it has to fit the type, and a secret has none.')
    return field


def _settings(data, fail):
    settings = data.get("settings", {})
    if not isinstance(settings, dict) or set(settings) - set(SETTING_SCOPES):
        fail(f'has "settings" that are not an object with {" and ".join(SETTING_SCOPES)}.')
    result = {}
    for scope in SETTING_SCOPES:
        entries = settings.get(scope, [])
        if not isinstance(entries, list):
            fail(f'has "settings" for the {scope} that are not a list.')
        fields = tuple(_setting_field(entry, fail) for entry in entries)
        if len({field.key for field in fields}) != len(fields):
            fail(f"lists a setting for the {scope} more than once.")
        result[f"{scope}_settings"] = fields
    return result


def load_manifest(module_name, module_dir):
    """Read and check the module.json in module_dir. Raises ManifestError for any problem."""
    path = Path(module_dir) / MANIFEST_FILE

    def fail(problem):
        raise ManifestError(f"Module {module_name!r}: {MANIFEST_FILE} {problem}")

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        fail("is missing; every module needs one next to its apps.py.")
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        fail(f"can't be read: {error}")

    if not isinstance(data, dict):
        fail("must contain a JSON object.")

    api = data.get("api")
    if "api" in data and (not isinstance(api, int) or isinstance(api, bool) or api < 1):
        fail('has an "api" that is not a whole number from 1.')
    requires = data.get("requires", [])
    if not isinstance(requires, list) or not all(isinstance(value, str) for value in requires):
        fail('has a "requires" that is not a list of texts.')
    problem = find_problem(api, requires)
    if problem:
        # Written for another contract, so the rest may well look different. Only take the texts.
        texts = [data.get(key) if isinstance(data.get(key), str) else "" for key in ("name", "description")]
        return ModuleManifest(name=texts[0].strip() or module_name, description=texts[1].strip(), uses=(), problem=problem)

    unknown = sorted(set(data) - _KEYS)
    if unknown:
        fail(f"has unknown keys: {', '.join(unknown)}. Allowed: {', '.join(sorted(_KEYS))}.")

    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        fail('needs "name": a non-empty English text.')
    description = data.get("description", "")
    if not isinstance(description, str):
        fail('has a "description" that is not a text.')

    uses = data.get("uses", [])
    if not isinstance(uses, list) or not all(isinstance(value, str) for value in uses):
        fail('has a "uses" that is not a list of texts.')
    unknown_uses = sorted(set(uses) - set(USES))
    if unknown_uses:
        fail(f'has unknown "uses" values: {", ".join(unknown_uses)}. Allowed: {", ".join(USES)}.')
    if len(uses) != len(set(uses)):
        fail('lists a "uses" value more than once.')

    return ModuleManifest(
        name=name.strip(), description=description.strip(), uses=tuple(uses), **_settings(data, fail),
    )
