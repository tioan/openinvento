"""Which checklist applies to an entry, and what is stored of the answers.

An entry uses the list of its own, else the one of its category, else the one of its inventory. A list with
``add_general`` adds the list that would apply without it. A list of its own without items therefore turns the
checklist off for an entry.
"""

from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from openinvento.api_errors import ApiError, api_error

from .models import Checklist, ChecklistKind, LoanCheck, LoanSettings

# The switch in the loan settings of an inventory for each kind of list.
SETTINGS = {ChecklistKind.LEND: "lending_checklists", ChecklistKind.RETURN: "return_checklists"}


def checklist_items(entries, kind):
    """The items that apply to each entry, by the entry's id. Empty for inventories that don't use this kind."""
    entries = list(entries)
    enabled = set(LoanSettings.objects.filter(
        **{SETTINGS[kind]: True}, inventory__in={entry.inventory_id for entry in entries},
    ).values_list("inventory_id", flat=True))
    active = [entry for entry in entries if entry.inventory_id in enabled]
    lists = {}
    if active:
        for checklist in Checklist.objects.filter(
            Q(entry__in=[entry.pk for entry in active])
            | Q(category__in={entry.category_id for entry in active if entry.category_id})
            | Q(inventory__in={entry.inventory_id for entry in active}),
            kind=kind,
        ).prefetch_related("items"):
            lists[checklist.entry_id, checklist.category_id, checklist.inventory_id] = checklist
    return {entry.pk: _merged(entry, lists) for entry in entries}


def _merged(entry, lists):
    items = []
    for place in ((entry.pk, None, None), (None, entry.category_id, None), (None, None, entry.inventory_id)):
        checklist = lists.get(place)
        if checklist is None:
            continue
        items = [*checklist.items.all(), *items]
        if not checklist.add_general:
            break
    return items


def open_problems(entries):
    """The open problems of each entry, newest first, by the entry's id. Entries without one are missing."""
    problems = {}
    for check in LoanCheck.objects.open_problems().filter(
        loan__entry__in=[entry.pk for entry in entries],
    ).select_related("loan__entry", "recorded_by").prefetch_related("loan__photos").order_by("-recorded_at", "position"):
        problems.setdefault(check.loan.entry_id, []).append(check)
    return problems


def check_answers(entries, kind, answers, key="entry"):
    """Compare the answers with the items that apply now. Returns pairs of item and answer by the ids of the entries.

    The entries are given by the ids that the answers name with ``key``: their own, or those of their loans.
    One refused entry refuses all. The ids of the items change whenever a list is saved, so an unknown one
    means that the client showed an older list. A problem counts as an answer, so broken things can come back.
    """
    if kind == ChecklistKind.LEND and any(answer["state"] == LoanCheck.State.PROBLEM for answer in answers):
        raise ValidationError({"checklist": ["Problems are only recorded on return."]})
    items = checklist_items(entries.values(), kind)
    applicable = {pk: items[entry.pk] for pk, entry in entries.items()}
    given = {(answer[key], answer["item"]): answer for answer in answers}
    if given.keys() - {(pk, item.pk) for pk, items in applicable.items() for item in items}:
        raise api_error(ApiError.CHECKLIST_CHANGED)
    pairs = {pk: [(item, given.get((pk, item.pk), {})) for item in items] for pk, items in applicable.items()}
    for pk, entry in entries.items():
        missing = [
            item.text for item, answer in pairs[pk]
            if item.required and answer.get("state", LoanCheck.State.OPEN) == LoanCheck.State.OPEN
        ]
        if missing:
            raise api_error(ApiError.CHECKLIST_INCOMPLETE, params={"item": entry.name, "open": missing})
    return pairs


def store_answers(loans, kind, checked, user, key="entry_id"):
    """Copy the items with their answers to the loans. Items without an answer are stored as open.

    ``key`` is the attribute of a loan that ``checked``, the result of check_answers, is sorted by.
    """
    now = timezone.now()
    LoanCheck.objects.bulk_create(
        LoanCheck(
            loan=loan, kind=kind, position=position, text=item.text, required=item.required,
            blocks_lending=item.blocks_lending,
            state=answer.get("state", LoanCheck.State.OPEN), note=answer.get("note", ""),
            recorded_by=user, recorded_at=now,
        )
        for loan in loans for position, (item, answer) in enumerate(checked[getattr(loan, key)])
    )
