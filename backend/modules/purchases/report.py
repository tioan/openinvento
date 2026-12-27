"""What the insurance report says about an inventory or one of its areas. report_pdf.py and report_csv.py write it.

Values come from values.py, so the report and the pages of the app always agree. Access isn't checked here.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction

from django.db.models import Count, F, Sum
from django.db.models.functions import Coalesce

from inventory.lifecycle import visible
from inventory.models import InventoryEntry
from inventory.pieces import serial_numbers_in_stock
from modules.costs import Basis

from .costs import to_cent
from .models import Disposal, PurchasedPiece, PurchaseLine
from .values import Note, load_values


class Kind(StrEnum):
    """Which value the report is about. They are never mixed."""

    PURCHASE = "purchase"
    REPLACEMENT = "replacement"


# In this order.
_NOTES = {
    Kind.PURCHASE: (Note.WITHOUT_PRICE, Note.AT_LEAST, Note.ESTIMATED, Note.WITHOUT_SHARES),
    Kind.REPLACEMENT: (Note.WITHOUT_REPLACEMENT,),
}


@dataclass(frozen=True)
class Options:
    kind: Kind = Kind.PURCHASE
    # Only what is in this area, or everything.
    area: InventoryEntry | None = None
    # Articles whose pieces are worth less together are left out. 0 leaves nothing out.
    lowest: Decimal = Decimal(0)
    # Also list what was disposed of from the first to the second day.
    period: tuple[date, date] | None = None
    # Both can name people, so the report leaves them out unless somebody wants them.
    with_notes: bool = False
    with_recipients: bool = False


@dataclass(frozen=True)
class Row:
    """One article."""

    name: str
    number: str
    # The names of what it is in, below the area.
    place: list[str]
    serial_numbers: list[str]
    # (day or None, shop) of every purchase that pieces are left from, the latest first.
    purchases: list[tuple[date | None, str]]
    pieces: int
    # By currency. Empty if the value is unknown.
    amounts: dict
    # For one piece, or None if the value is unknown or in several currencies.
    each: Decimal | None
    # The pieces didn't all cost the same.
    each_is_average: bool
    notes: list[Note]
    # The name of the file with its first photo, or None.
    photo: str | None

    @property
    def at_least(self):
        return Note.AT_LEAST in self.notes


@dataclass(frozen=True)
class DisposalRow:
    """Pieces that were disposed of, with the value that was saved then."""

    day: date
    reason: str
    name: str
    # With the area.
    place: list[str]
    serial_numbers: list[str]
    pieces: int
    # By currency. Empty if the value is unknown.
    amounts: dict
    notes: list[Note]
    # By currency, empty if there was nothing.
    received: dict
    # Empty if there is none or the report leaves it out.
    note: str
    recipient: str

    @property
    def at_least(self):
        return Note.AT_LEAST in self.notes


@dataclass
class Sums:
    articles: int = 0
    amounts: dict = field(default_factory=dict)
    # How many articles each note is about.
    notes: dict = field(default_factory=dict)

    def add(self, amounts, notes=()):
        self.articles += 1
        for currency, amount in amounts.items():
            self.amounts[currency] = self.amounts.get(currency, Decimal(0)) + amount
        for note in notes:
            self.notes[note] = self.notes.get(note, 0) + 1

    @property
    def at_least(self):
        return Note.AT_LEAST in self.notes


@dataclass
class Group:
    # The name of the area, or None for what is in no area.
    name: str | None
    rows: list[Row] = field(default_factory=list)
    sums: Sums = field(default_factory=Sums)


@dataclass
class Report:
    inventory: str
    options: Options
    day: date
    # Those with articles, by name. What is in no area comes last.
    groups: list[Group] = field(default_factory=list)
    sums: Sums = field(default_factory=Sums)
    # Below the lowest value.
    left_out: Sums = field(default_factory=Sums)
    # Left out as well, because nobody knows whether they reach it.
    left_out_unknown: int = 0
    # The earliest first, whatever the lowest value is. Their sums count disposals instead of articles.
    disposals: list[DisposalRow] = field(default_factory=list)
    disposed: Sums = field(default_factory=Sums)
    received: Sums = field(default_factory=Sums)

    def notes(self):
        """[(note, how many articles)] for the whole report."""
        return [(note, self.sums.notes[note]) for note in _NOTES[self.options.kind] if note in self.sums.notes]


def build_report(settings, options, day):
    values = load_values(settings)
    details = _Details(settings.inventory_id)
    report = Report(settings.inventory.name, options, day)
    if options.area is not None:
        groups = [(options.area.name, values.inside(options.area.pk))]
    else:
        groups = [(area.name, values.inside(area.pk)) for area in values.areas()]
        groups.append((None, values.outside_areas()))
    for name, articles in groups:
        group = Group(name)
        for value in articles:
            if not value.stock:
                continue
            amounts = _amounts(value, options.kind)
            notes = [note for note in _NOTES[options.kind] if note in value.notes]
            if options.lowest and not amounts:
                report.left_out_unknown += 1
            elif Note.AT_LEAST not in notes and amounts and max(amounts.values()) < options.lowest:
                # With pieces of unknown price it could be worth more, so it stays.
                report.left_out.add(amounts)
            else:
                place = values.place(value.entry)
                group.rows.append(details.row(value, place if name is None else place[1:], options.kind, amounts, notes))
                group.sums.add(amounts, notes)
                report.sums.add(amounts, notes)
        if group.rows:
            group.rows.sort(key=lambda row: ([name.casefold() for name in row.place], row.name.casefold(), row.number))
            report.groups.append(group)
    if options.period is not None:
        _add_disposals(report, settings.inventory_id)
    return report


def _add_disposals(report, inventory):
    options = report.options
    disposals = Disposal.objects.filter(inventory=inventory, disposed_on__range=options.period)
    if options.area is not None:
        # Where the articles were at that time.
        disposals = disposals.filter(area=options.area)
    for disposal in disposals.order_by("disposed_on", "created_at", "pk").select_related("entry").prefetch_related("pieces"):
        if options.kind == Kind.PURCHASE:
            amounts = {currency: Decimal(amount) for currency, amount in disposal.amounts.items()}
            notes = [note for note in _NOTES[options.kind] if note in disposal.notes]
        elif disposal.replacement is None:
            amounts, notes = {}, [Note.WITHOUT_REPLACEMENT]
        else:
            amounts, notes = {disposal.replacement_currency: disposal.replacement}, []
        entry = disposal.current_entry
        row = DisposalRow(
            day=disposal.disposed_on, reason=disposal.reason, name=entry.name if entry else disposal.entry_name,
            place=disposal.place, serial_numbers=[each.serial_number for each in disposal.pieces.all() if each.serial_number],
            pieces=disposal.quantity, amounts=amounts, notes=notes,
            received={disposal.received_currency: disposal.received} if disposal.received else {},
            note=disposal.note if options.with_notes else "",
            recipient=disposal.recipient if options.with_recipients else "",
        )
        report.disposals.append(row)
        report.disposed.add(row.amounts, row.notes)
        report.received.add(row.received)


def _amounts(value, kind):
    """What all pieces of an article in stock are worth, by currency."""
    if kind == Kind.PURCHASE:
        return value.cost.amounts
    return {} if value.replacement is None else {value.replacement.currency: value.replacement_amount}


class _Details:
    """What the values don't know about the articles, with a few queries for the whole inventory."""

    def __init__(self, inventory):
        self.articles = {
            pk: (number, small or photo) for pk, number, small, photo in
            InventoryEntry.objects.filter(inventory=inventory, type="article")
            .values_list("pk", "identifier", "image_small", "image")
        }
        self.serial_numbers = serial_numbers_in_stock(inventory)
        self.purchases = {}
        # How many recorded pieces of a line are gone in another way than back to the shop.
        gone = dict(
            PurchasedPiece.objects.filter(
                line__purchase__inventory=inventory, line__purchase__cancelled_at=None, returned=None,
                piece__gone_at__isnull=False,
            )
            .values("line").annotate(pieces=Count("pk")).values_list("line", "pieces")
        )
        lines = (
            PurchaseLine.objects
            .filter(visible("entry__"), purchase__inventory=inventory, purchase__cancelled_at=None, entry__inventory=inventory)
            .annotate(returned=Coalesce(Sum("returns__quantity"), 0)).filter(returned__lt=F("quantity"))
            .order_by(F("purchase__purchased_on").desc(nulls_last=True), "-purchase__created_at", "purchase", "position")
        )
        for line, left, entry, purchase, day, shop in lines.values_list(
            "pk", F("quantity") - F("returned"), "entry", "purchase", "purchase__purchased_on", "purchase__shop",
        ):
            if gone.get(line, 0) >= left:
                continue
            # An article can be in several lines of the same purchase.
            self.purchases.setdefault(entry, {})[purchase] = (day, shop)

    def row(self, value, place, kind, amounts, notes):
        entry, cost = value.entry, value.cost
        number, photo = self.articles.get(entry.pk, ("", ""))
        each, average = None, False
        if kind == Kind.REPLACEMENT:
            each = None if value.replacement is None else value.replacement.amount
        elif len(amounts) == 1:
            pieces = value.stock - cost.unknown
            [amount] = amounts.values()
            # Not from the rounded amount if the average is known.
            each = to_cent(Fraction(amount) / pieces) if cost.own else cost.prices.average
            average = cost.basis == Basis.AVERAGE or (cost.basis != Basis.PRICE and pieces > 1)
        return Row(
            name=entry.name, number=number, place=place, serial_numbers=self.serial_numbers.get(entry.pk, []),
            purchases=list(self.purchases.get(entry.pk, {}).values()), pieces=value.stock, amounts=amounts, each=each,
            each_is_average=average, notes=notes, photo=photo or None,
        )
