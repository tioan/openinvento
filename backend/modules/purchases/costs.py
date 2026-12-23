"""What each line of a purchase cost with its part of postage and discount.

Everything is calculated exactly, with fractions, and only rounded for display.
"""

from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

CENT = Decimal("0.01")


def total(amounts, postage, discount):
    """What the receipt says at the bottom, or None if a price is unknown or there are no lines."""
    if not amounts or None in amounts:
        return None
    return sum(amounts) + postage - discount


def exact_shares(amounts, quantities, postage, discount):
    """The part of the total that falls to each line, in proportion to its amount.

    If everything was free, the pieces decide instead of the amounts. If any amount is unknown, postage and discount
    can't be split fairly: the known lines then count with their amount alone, the others are None.
    """
    whole = total(amounts, postage, discount)
    if whole is None:
        return [None if amount is None else Fraction(amount) for amount in amounts]
    weights = amounts if any(amounts) else quantities
    return [Fraction(whole) * Fraction(weight) / Fraction(sum(weights)) for weight in weights]


def exact_price(share, refunds, pieces):
    """What each piece cost that wasn't returned, or None if that is unknown or no piece is left.

    A refund can be higher than the share of its line, for example with the postage of other lines.
    """
    if share is None or not pieces:
        return None
    return max(share - Fraction(refunds), Fraction(0)) / pieces


def price_per_piece(share, refunds, pieces):
    """exact_price() for display."""
    price = exact_price(share, refunds, pieces)
    return None if price is None else to_cent(price)


def rounded_shares(shares):
    """The shares in cents. Their sum is the same as before, so they always add up to the total.

    Rounded down first; the cents that are missing then go to the lines that lost the most.
    """
    known = [index for index, share in enumerate(shares) if share is not None]
    cents = {index: int(shares[index] * 100) for index in known}
    missing = int(sum(shares[index] for index in known) * 100) - sum(cents.values())
    for index in sorted(known, key=lambda index: (cents[index] - shares[index] * 100, index))[:missing]:
        cents[index] += 1
    return [Decimal(cents[index]) * CENT if index in cents else None for index in range(len(shares))]


def to_cent(value):
    """A single amount for display, like the price per piece."""
    return (Decimal(value.numerator) / Decimal(value.denominator)).quantize(CENT, rounding=ROUND_HALF_UP)
