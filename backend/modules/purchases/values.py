"""What the articles in stock are worth: what they had cost, and next to it what buying them again would cost.

Nothing is stored except the replacement values that members enter. load_values() reads an inventory with a fixed
number of queries, and prices.py knows the prices. The value of an article is rounded to the cent and everything else
adds these up, so the values of articles, boxes and areas always add up to the total.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum

from inventory.lifecycle import visible
from inventory.models import InventoryEntry, Piece
from modules.costs import Cost

from .models import ReplacementValue
from .prices import ArticlePrices, article_prices, cost_of


class Note(StrEnum):
    """What a total has to say about some of its articles, so that nobody takes it for more than it is."""

    # In none of the amounts.
    WITHOUT_PRICE = "without_price"
    # Only some of the pieces are in the amount, because the price of the others is unknown.
    AT_LEAST = "at_least"
    # The average also counted for pieces that nobody has recorded a price for, or not one in its currency.
    ESTIMATED = "estimated"
    # Without postage and discount, because those couldn't be split.
    WITHOUT_SHARES = "without_shares"
    # Only in the total of the purchase prices.
    WITHOUT_REPLACEMENT = "without_replacement"


def notes_of(cost):
    """What a cost has to say about itself."""
    notes = {
        Note.WITHOUT_PRICE: not cost.amounts,
        Note.AT_LEAST: cost.unknown,
        Note.ESTIMATED: cost.estimated,
        Note.WITHOUT_SHARES: cost.without_shares,
    }
    return {note for note, applies in notes.items() if applies}


@dataclass(frozen=True)
class ArticleValue:
    entry: InventoryEntry
    # Of all pieces in stock.
    cost: Cost
    # For one piece, or None.
    replacement: ReplacementValue | None

    @property
    def stock(self):
        return max(self.entry.quantity, 0)

    @property
    def replacement_amount(self):
        """Of all pieces in stock."""
        return None if self.replacement is None else self.replacement.amount * self.stock

    @property
    def notes(self):
        """An article that isn't in stock is worth nothing, so nothing is missing either."""
        if not self.stock:
            return set()
        notes = notes_of(self.cost)
        if self.replacement is None:
            notes.add(Note.WITHOUT_REPLACEMENT)
        return notes


@dataclass
class Totals:
    """Sums by currency. Nothing is converted."""

    # In stock.
    articles: int = 0
    amounts: dict = field(default_factory=lambda: defaultdict(Decimal))
    replacement: dict = field(default_factory=lambda: defaultdict(Decimal))
    # How many articles each note is about.
    notes: dict = field(default_factory=lambda: defaultdict(int))

    def add(self, value):
        if not value.stock:
            return
        self.articles += 1
        for currency, amount in value.cost.amounts.items():
            self.amounts[currency] += amount
        if value.replacement is not None:
            self.replacement[value.replacement.currency] += value.replacement_amount
        for note in value.notes:
            self.notes[note] += 1


class Values:
    """The entries of an inventory as a tree, with the value of its articles."""

    def __init__(self, entries, articles):
        self.entries = {entry.pk: entry for entry in entries}
        # ArticleValue by the id of the article.
        self.articles = articles
        self._children = defaultdict(list)
        for entry in entries:
            self._children[entry.parent_id].append(entry)

    def has_contents(self, entry_id):
        return bool(self._children.get(entry_id))

    def areas(self):
        return [entry for entry in self._children[None] if entry.type == "area"]

    def inside(self, entry_id=None):
        """The values of all articles in or below an entry, itself included, or of the whole inventory."""
        waiting = [self.entries[entry_id]] if entry_id is not None else list(self._children[None])
        found = []
        while waiting:
            entry = waiting.pop()
            if entry.pk in self.articles:
                found.append(self.articles[entry.pk])
            waiting += self._children.get(entry.pk, ())
        return found

    def total(self, entry_id=None):
        return add_up(self.inside(entry_id))

    def outside_areas(self):
        """The values of all articles that are in no area."""
        return [value for entry in self._children[None] if entry.type != "area" for value in self.inside(entry.pk)]

    def total_outside_areas(self):
        return add_up(self.outside_areas())

    def place(self, entry):
        """The names of everything the entry is in, from the outside in."""
        names = []
        while entry.parent_id is not None:
            entry = self.entries[entry.parent_id]
            names.append(entry.name)
        return names[::-1]


def add_up(values):
    totals = Totals()
    for value in values:
        totals.add(value)
    return totals


def load_values(settings, entry=None):
    """The Values of the inventory with these purchase settings. Access isn't checked.

    With ``entry``, only what is in or below it is there for sure. That saves time for a single article.
    """
    inventory_id = settings.inventory_id
    if entry is not None and not entry.children.exists():
        # Usually an article. Everything else reads the whole inventory.
        entries = [entry]
        only = {each.pk for each in entries if each.type == "article"}
    else:
        entries = list(
            InventoryEntry.objects.filter(inventory=inventory_id)
            .only("uuid", "name", "type", "parent_id", "quantity", "inventory_id").order_by("name", "uuid")
        )
        only = None
    prices = article_prices(inventory_id, only)

    pieces = Piece.objects.filter(visible("entry__"), entry__inventory=inventory_id, gone_at=None)
    replacements = ReplacementValue.objects.filter(inventory=inventory_id)
    if only is not None:
        pieces, replacements = pieces.filter(entry__in=only), replacements.filter(entry__in=only)
    recorded = defaultdict(list)
    for piece_id, entry_id in pieces.values_list("pk", "entry_id"):
        recorded[entry_id].append(piece_id)
    replacement = {each.entry_id: each for each in replacements}

    nothing = ArticlePrices()
    return Values(entries, {
        each.pk: ArticleValue(
            each, _cost(each, prices.get(each.pk, nothing), recorded[each.pk], settings.currency), replacement.get(each.pk),
        )
        for each in entries if each.type == "article"
    })


def _cost(entry, prices, recorded, currency):
    if entry.quantity <= 0:
        return Cost()
    # With more recorded pieces than there are in stock, nobody knows which one is gone. Then the average counts.
    return cost_of(prices, entry.quantity, recorded if len(recorded) <= entry.quantity else (), currency)


def noted(values, note, entry_id=None):
    """The values of the articles that a total has this note about, by name."""
    found = [value for value in values.inside(entry_id) if note in value.notes]
    return sorted(found, key=lambda value: (value.entry.name.casefold(), str(value.entry.pk)))


def amounts_data(amounts):
    return [{"currency": currency, "amount": f"{amount:.2f}"} for currency, amount in sorted(amounts.items())]


def totals_data(totals):
    return {
        "articles": totals.articles,
        "purchase": amounts_data(totals.amounts),
        "replacement": amounts_data(totals.replacement),
        "notes": {note.value: totals.notes.get(note, 0) for note in Note},
    }


def article_data(value):
    """The value of one article with everything its card says about it."""
    cost, replacement = value.cost, value.replacement
    return {
        "stock": value.stock,
        "purchase": amounts_data(cost.amounts),
        "basis": cost.basis,
        # How many of the pieces count with their own price, and how many have none.
        "own": cost.own,
        "unknown": cost.unknown,
        "prices": None if cost.prices is None else {
            "currency": cost.prices.currency,
            "average": f"{cost.prices.average:.2f}",
            "known": cost.prices.known,
            "bought": cost.prices.bought,
        },
        "notes": sorted(value.notes),
        "replacement": None if replacement is None else {
            "each": f"{replacement.amount:.2f}",
            "currency": replacement.currency,
            "amount": f"{value.replacement_amount:.2f}",
        },
    }
