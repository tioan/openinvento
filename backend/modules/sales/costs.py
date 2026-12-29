"""What sold pieces had cost, from modules/costs.py, and the difference to what was paid for them."""

from decimal import Decimal

from modules.costs import Basis, Cost, can_see_costs


def may_see_costs(request, inventory):
    """Never with an API key: purchases can't be read with one either."""
    return request.auth is None and can_see_costs(request.user, inventory.pk)


def cost_fields(cost):
    """A Cost as the fields of SavedCost."""
    return {"cost": cost.amount, "cost_currency": cost.currency, "cost_basis": cost.basis}


def _saved(row):
    return Cost(row.cost, row.cost_currency, Basis(row.cost_basis))


def total_cost(sale):
    """The Cost that is saved with a sale; that of a kit is the sum of its articles."""
    return _saved(sale) if sale.kit_id is None else total([_saved(item) for item in sale.items.all()])


def total(found):
    """The sum of several Costs. If one is unknown, it is at least the others."""
    if len(found) == 1:
        return found[0]
    known = [cost for cost in found if cost.amount is not None]
    if any(cost.basis == Basis.CURRENCIES for cost in found) or len({cost.currency for cost in known}) > 1:
        return Cost(basis=Basis.CURRENCIES)
    if not known:
        return Cost()
    order = list(Basis)
    # The least exact one counts for all of them.
    basis = min((cost.basis for cost in found), key=order.index)
    return Cost(
        sum((cost.amount for cost in known), Decimal(0)), known[0].currency,
        Basis.AT_LEAST if basis == Basis.UNKNOWN else basis,
    )


def difference(sale, cost):
    """What was paid minus what it had cost, or None if one of the two isn't exactly known or in another currency."""
    if cost.amount is None or cost.basis == Basis.AT_LEAST:
        return None
    # Given away: there is no currency to compare.
    if sale.price and sale.currency != cost.currency:
        return None
    return sale.price * sale.quantity - cost.amount
