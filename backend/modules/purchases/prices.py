"""What the articles of an inventory had cost per piece, according to all purchases that are recorded there.

article_prices() reads them for any number of articles with the same few queries. Everything else only calculates.
"""

from dataclasses import dataclass, field
from fractions import Fraction

from django.db.models import Case, F, Prefetch, When

from inventory.lifecycle import not_deleted
from modules.costs import Basis, Cost, Prices

from .access import Level, level_of, settings_of
from .costs import exact_price, exact_shares, to_cent
from .models import Purchase, PurchaseLine


@dataclass(frozen=True)
class LinePrice:
    """What a line of a purchase says about each of its pieces."""

    # Exact, with its share of postage and discount and after refunds. None if it is unknown.
    price: Fraction | None
    currency: str
    # Without the returned ones.
    pieces: int
    # Postage or discount couldn't be split, because another price in the same purchase is unknown.
    without_shares: bool


@dataclass
class ArticlePrices:
    # The latest purchase first. Those without a date come last.
    lines: list[LinePrice] = field(default_factory=list)
    # The same, by the id of a recorded piece. If it was bought more than once, the latest purchase counts.
    by_piece: dict = field(default_factory=dict)

    def currency(self, preferred):
        """The preferred currency if a price is known in it, otherwise that of the latest known price, or None."""
        known = [line.currency for line in self.lines if line.price is not None]
        return preferred if preferred in known else next(iter(known), None)

    def exact_average(self, currency):
        """Of all pieces with a known price in this currency."""
        known = self.known(currency)
        return sum(line.price * line.pieces for line in known) / sum(line.pieces for line in known)

    def summary(self, currency):
        known = self.known(currency)
        prices = [to_cent(line.price) for line in known]
        return Prices(
            currency=currency,
            average=to_cent(self.exact_average(currency)),
            lowest=min(prices),
            highest=max(prices),
            last=prices[0],
            known=sum(line.pieces for line in known),
            bought=sum(line.pieces for line in self.lines),
        )

    def known(self, currency):
        return [line for line in self.lines if line.currency == currency and line.price is not None]


def article_prices(inventory_id, entry_ids=None):
    """{entry id: ArticlePrices} for these articles of an inventory, or for all of them.

    Without the articles that no purchase has. Those that are in another inventory by now don't count, and pieces that
    went back to the shop or belong to a cancelled purchase don't either.
    """
    purchases = Purchase.objects.filter(inventory=inventory_id, cancelled_at=None)
    if entry_ids is not None:
        purchases = purchases.filter(pk__in=PurchaseLine.objects.filter(entry__in=entry_ids).values("purchase"))
    # All lines, because they share the postage.
    lines = PurchaseLine.objects.annotate(entry_inventory=Case(When(not_deleted("entry__"), then=F("entry__inventory"))))
    result = {}
    for purchase in purchases.prefetch_related(Prefetch("lines", lines), "lines__returns", "lines__pieces"):
        for line, price in _line_prices(purchase):
            if line.entry_inventory != purchase.inventory_id or not price.pieces:
                continue
            if entry_ids is not None and line.entry_id not in entry_ids:
                continue
            article = result.setdefault(line.entry_id, ArticlePrices())
            article.lines.append(price)
            for purchased in line.pieces.all():
                if purchased.piece_id is not None and purchased.returned_id is None:
                    article.by_piece.setdefault(purchased.piece_id, price)
    return result


def _line_prices(purchase):
    lines = list(purchase.lines.all())
    amounts = [line.amount for line in lines]
    shares = exact_shares(amounts, [line.quantity for line in lines], purchase.postage, purchase.discount)
    without_shares = None in amounts and bool(purchase.postage or purchase.discount)
    for line, share in zip(lines, shares, strict=True):
        returns = line.returns.all()
        left = line.quantity - sum(row.quantity for row in returns)
        price = exact_price(share, sum(row.refund for row in returns), left)
        yield line, LinePrice(price, purchase.currency, left, without_shares)


def cost_of(article, quantity, piece_ids, preferred_currency):
    """What so many pieces of an article had cost, as a Cost. The recorded ones among them count with their own price.

    The others count with the average, and so does a recorded one that is in no purchase. One that is in a purchase
    without a price is unknown: the average of the others says nothing about it.
    """
    own = [article.by_piece[pk] for pk in piece_ids if pk in article.by_piece]
    # How many pieces, what each cost, in which currency.
    parts = [(1, line.price, line.currency) for line in own]
    used = [line for line in own if line.price is not None]
    currency = article.currency(preferred_currency)
    summary = None if currency is None else article.summary(currency)
    others = quantity - len(own)
    if others:
        parts.append((others, None if summary is None else article.exact_average(currency), currency))
        used += article.known(currency)
    known = [part for part in parts if part[1] is not None]
    if not known:
        return Cost(own=len(own), prices=summary)
    exact = {}
    for pieces, price, part_currency in known:
        exact[part_currency] = exact.get(part_currency, 0) + pieces * price
    amounts = {part_currency: to_cent(Fraction(amount)) for part_currency, amount in exact.items()}
    if others and summary is not None:
        # The pieces that count in the currency of the average, and all that were bought.
        counted = others + sum(line.price is not None and line.currency == currency for line in own)
        estimated = summary.known < max(summary.bought, counted)
    else:
        estimated = False
    fields = {
        "own": len(own),
        "prices": summary,
        "without_shares": any(line.without_shares for line in used),
        "amounts": amounts,
        "unknown": sum(pieces for pieces, price, _ in parts if price is None),
        "estimated": estimated,
    }
    if len(amounts) > 1:
        return Cost(basis=Basis.CURRENCIES, **fields)
    if len(known) < len(parts):
        basis = Basis.AT_LEAST
    elif not others:
        basis = Basis.PIECE
    else:
        basis = Basis.PRICE if summary.lowest == summary.highest else Basis.AVERAGE
    [(currency, amount)] = amounts.items()
    return Cost(amount, currency, basis, **fields)


def answer_costs(inventory_id, questions, currency):
    """Answers modules/costs.py."""
    found = article_prices(inventory_id, {question.entry_id for question in questions})
    return [
        cost_of(found.get(question.entry_id, ArticlePrices()), question.quantity, question.pieces, currency)
        for question in questions
    ]


def can_see(user, inventory_id):
    """Answers modules/costs.py: whoever may see the purchases may see what things had cost."""
    return level_of(user, settings_of(inventory_id)) >= Level.SEE
