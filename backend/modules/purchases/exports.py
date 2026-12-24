"""The values of articles in the export of an inventory and in the metrics, only for those who may see purchases."""

from account_auth.roles import inventories_for
from modules.more_metrics import Gauge

from .access import Level, level_of, settings_of
from .models import PurchaseSettings
from .values import Note, load_values

COLUMNS = (
    "purchase_value", "value_currency", "purchase_value_basis", "replacement_value", "replacement_value_currency",
)


def entry_columns(user, inventory):
    """Answers modules/export_columns.py. The values are for all pieces in stock, as on the pages of the articles.

    An article bought in several currencies has no single value, so only its basis says so. Articles without a price
    or not in stock have empty cells.
    """
    settings = settings_of(inventory)
    if level_of(user, settings) < Level.SEE:
        return None
    rows = {}
    for entry_id, value in load_values(settings).articles.items():
        if not value.stock:
            continue
        row = {}
        if value.cost.amounts:
            row["purchase_value_basis"] = value.cost.basis
        if value.cost.amount is not None:
            row |= {"purchase_value": value.cost.amount, "value_currency": value.cost.currency}
        if value.replacement is not None:
            row |= {
                "replacement_value": value.replacement_amount, "replacement_value_currency": value.replacement.currency,
            }
        if row:
            rows[entry_id] = row
    return rows


def gauges(user):
    """Answers modules/more_metrics.py, for the inventories whose purchases the user may see."""
    amounts, without_price, incomplete = [], [], []
    for settings in PurchaseSettings.objects.filter(inventory__in=inventories_for(user)).select_related("owner").order_by("pk"):
        if level_of(user, settings) < Level.SEE:
            continue
        total = load_values(settings).total()
        labels = {"inventory_uuid": settings.inventory_id}
        # 0 in the usual currency instead of a metric that comes and goes.
        found = total.amounts or {settings.currency: 0}
        amounts += [({**labels, "currency": currency}, amount) for currency, amount in sorted(found.items())]
        without_price.append((labels, total.notes.get(Note.WITHOUT_PRICE, 0)))
        incomplete.append((labels, total.notes.get(Note.AT_LEAST, 0)))
    if not amounts:
        return []
    return [
        Gauge(
            "openinvento_inventory_value",
            "Value of the articles in stock at purchase prices. Articles without a known price are missing in it.",
            amounts,
        ),
        Gauge(
            "openinvento_inventory_entries_without_price",
            "Number of articles in stock without a known price.",
            without_price,
        ),
        Gauge(
            "openinvento_inventory_entries_with_incomplete_price",
            "Number of articles in stock of which only some pieces have a known price.",
            incomplete,
        ),
    ]
