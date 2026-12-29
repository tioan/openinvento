"""Extension point: what articles had cost when they were bought, for modules that compare it with something.

The module that knows the prices registers a provider in the ready() of its AppConfig, and other modules ask costs(),
so neither has to import the other. The answer is not for everybody: whoever passes it on asks can_see_costs() first.
"""

from dataclasses import dataclass, field
from decimal import Decimal

from django.db import models

from account_auth.models import InstanceSettings


class Basis(models.TextChoices):
    """How a cost was found, from no answer to the most exact one."""

    # No price is known, or no enabled module knows prices.
    UNKNOWN = "", "Unknown"
    # Bought in more than one currency. Nothing is converted, so there is no amount.
    CURRENCIES = "currencies", "Several currencies"
    # Only some of the prices are known. The amount is what those pieces cost.
    AT_LEAST = "at_least", "At least"
    AVERAGE = "average", "Average"
    # Every piece of the article cost the same.
    PRICE = "price", "One price"
    # What exactly these pieces cost.
    PIECE = "piece", "By piece"


@dataclass(frozen=True)
class Prices:
    """The prices of an article in one currency, each for one piece and rounded to the cent."""

    currency: str
    # Weighted by the number of pieces.
    average: Decimal
    lowest: Decimal
    highest: Decimal
    # Of the latest purchase.
    last: Decimal
    # How many pieces these prices are for, of all that were bought and kept. The price of the others is unknown or in
    # another currency.
    known: int
    bought: int


@dataclass(frozen=True)
class CostQuestion:
    """So many pieces of an article. pieces are the ids of the recorded ones among them, as far as they are known."""

    entry_id: object
    quantity: int
    pieces: tuple = ()


@dataclass(frozen=True)
class Cost:
    """What the pieces of a CostQuestion had cost together."""

    # Rounded to the cent. None if the basis is UNKNOWN or CURRENCIES.
    amount: Decimal | None = None
    currency: str = ""
    basis: Basis = Basis.UNKNOWN
    # How many of the pieces counted on their own.
    own: int = 0
    # What the others were calculated with, also if there are none. None if no price is known.
    prices: Prices | None = None
    # A price that counted is without postage and discount, because those couldn't be split.
    without_shares: bool = False
    # The amount by its currency, each rounded to the cent. More than one only if the basis is CURRENCIES.
    amounts: dict = field(default_factory=dict)
    # How many of the pieces have no known price, so they are in none of the amounts. 0 if no price is known at all.
    unknown: int = 0
    # The average also counted for pieces that nobody has recorded a price for, or not one in its currency.
    estimated: bool = False


# (module name, provider, can_see), or None as long as no module has registered one.
_registered = None


def register_costs_provider(module_name, provider, can_see):
    """Let a module answer costs(). There can be only one such module.

    provider(inventory_id, questions, currency) gets a non-empty list and returns one Cost for each question, in the
    same order. can_see(user, inventory_id) says whether the user may know what things had cost. Both are only called
    while the module is enabled.
    """
    global _registered
    if _registered is not None and _registered[0] != module_name:
        raise ValueError(f"Module {module_name!r} can't provide costs, module {_registered[0]!r} already does.")
    _registered = (module_name, provider, can_see)


def _enabled():
    return _registered is not None and _registered[0] in InstanceSettings.get_solo().enabled_modules


def can_see_costs(user, inventory_id):
    """Whether the user may know what articles of the inventory had cost. Always no if no enabled module knows it."""
    return _enabled() and _registered[2](user, inventory_id)


def costs(inventory_id, questions, currency):
    """Return a Cost for each CostQuestion. Only purchases in this inventory count.

    If an article was bought in several currencies, the average is that in ``currency``, or without one in the
    currency of the latest purchase. The number of queries doesn't depend on the number of questions. Access isn't
    checked.
    """
    questions = list(questions)
    if not questions or not _enabled():
        return [Cost() for _ in questions]
    return _registered[1](inventory_id, questions, currency)
