"""Extension point: what modules add to the answer of the metrics module.

A module registers a provider in the ready() of its AppConfig, so neither module has to import the other.
"""

from dataclasses import dataclass

from account_auth.models import InstanceSettings

# {module name: provider}
_registered = {}


@dataclass(frozen=True)
class Gauge:
    # Starts with openinvento_.
    name: str
    help: str
    # Pairs of labels, as a dict, and a number.
    samples: list


def register_metrics(module_name, provider):
    """provider(user) returns a list of Gauge with only what this user may see. It is only called while the module is
    enabled. Usually the user is the owner of an API key. An instance administrator sees the counts of every inventory,
    so the provider has to decide itself whether that is enough for its numbers.
    """
    _registered[module_name] = provider


def module_metrics(user):
    if not _registered:
        return []
    enabled = InstanceSettings.get_solo().enabled_modules
    return [gauge for module_name, provider in _registered.items() if module_name in enabled for gauge in provider(user)]
