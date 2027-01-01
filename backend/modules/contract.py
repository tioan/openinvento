"""The contract between core and modules: what a module can rely on.

It consists of everything that README.md in this directory describes: the keys of module.json, the extension
points, the functions to import from modules.* and the slots of the frontend.

Modules in this repository are changed together with core and don't name a version. A module from outside
names the one it was written for in its module.json:

    "api": 2,
    "requires": ["some-addition"]

- API_VERSION goes up when something is removed or changed so that modules written for it break.
- ADDITIONS lists what came later without breaking anything, by name. A module that needs one lists it under
  "requires", so that it isn't loaded by an older version of OpenInvento that doesn't have it. When
  API_VERSION goes up, the list starts empty again, because the new version includes everything until then.

A module that doesn't fit isn't loaded. The instance settings show it with the reason, and it can't be enabled.
"""

from dataclasses import dataclass

# 2: the members of an inventory have roles, and every view says what it needs (checks.py, modules.E005).
API_VERSION = 2
ADDITIONS = (
    "entry-actions", "entry-event-batch", "entry-event-pieces", "entry-uses", "last-use", "list-actions", "print-actions",
    "print-contents", "print-label-batches", "profile-images", "register-public-page",
)


@dataclass(frozen=True)
class ContractProblem:
    # A code that the frontend translates (settings.admin.modules.problems.<code>).
    code: str
    # In English, for the log and the system check.
    text: str
    missing: tuple[str, ...] = ()


def find_problem(api, requires):
    """Return why a module can't run here, or None. api is None for the modules in this repository."""
    if api is not None and api > API_VERSION:
        return ContractProblem("needs_newer_core", f"It is written for version {api} of the module API, this is {API_VERSION}.")
    if api is not None and api < API_VERSION:
        return ContractProblem("needs_newer_module", f"It is written for version {api} of the module API, this is {API_VERSION}.")
    missing = tuple(sorted(set(requires) - set(ADDITIONS)))
    if missing:
        return ContractProblem("needs_newer_core", f"It needs {', '.join(missing)}, which this version doesn't have.", missing)
    return None
