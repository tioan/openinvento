"""No answer has archived entries or those in the trash by accident (see inventory/lifecycle.py).

Next to every entry of the example requests of tests_role_routes.py there is an archived and a deleted twin with the
same loans, offers, purchases and so on. So a new route is checked as soon as it has its example there.
"""

import io
import json
import re
import traceback
import zipfile
from collections import defaultdict
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.test import SimpleTestCase
from django.utils import timezone

from account_auth.models import InstanceSettings, InventoryRole
from account_auth.tests.tests_role_routes import (
    Case,
    World,
    core_cases,
    module_examples,
)
from inventory.models import Barcode, InventoryEntry, Label
from modules.registry import get_available_modules

from .hidden_twins import (
    ARCHIVED,
    MARKS,
    MARKS_OF_PARTS,
    NAMES,
    TRASHED,
    Twins,
    TwinWorld,
)

BACKEND = Path(settings.BASE_DIR)

# Requests whose answer may have archived entries, each with the reason. "*" stands for the rest of a name.
SHOWS_ARCHIVED = {
    "ExportInventoryView.GET*": "a full copy of the inventory, with the status",
    "loans.LoanViewSet.list": "what is lent has to come back, also if it is archived",
    "loans.ReservationViewSet.list": "somebody was promised something and can cancel it",
    "loans.ReservationRequestViewSet.list": "a record of what was asked for",
    "loans.ProblemViewSet.list": "the problem is still open",
    "loans.CalendarView.GET": "the loan is still open",
    "collections.CollectionViewSet.requests": "a record of what was asked for",
    "purchases.PurchaseListView.GET": "a record", "purchases.PurchaseView.GET": "a record",
    "purchases.ExportView.GET": "a record", "purchases.DisposalListView.GET": "a record",
    "sales.SaleListView.GET": "a record", "sales.RequestListView.GET": "a record",
    "stocktake.StocktakeViewSet.list": "a record",
}
# Nobody shows what is in the trash, except as the name in a record that stays.
SHOWS_TRASHED = {
    "TrashView.GET": "the trash itself",
    "loans.LoanViewSet.list": "what is lent has to come back, so whoever has it still sees it by name",
}
# These still name the pieces that were bought or sold.
NAMES_PIECES_OF_TRASHED = {
    "purchases.PurchaseListView.GET": "a record", "purchases.PurchaseView.GET": "a record",
    "purchases.ExportView.GET": "a record", "stocktake.StocktakeViewSet.list": "its own ID, not of a piece",
}
# Requests for one entry that an archived one refuses, although an active one doesn't, with the code of the error.
REFUSES_ARCHIVED = {
    **dict.fromkeys((
        "PieceGoneView.POST",
        "PieceBackView.POST",
        "EntryStockView.POST",
        "EntryStockView.POST adding",
        "EntryStockView.POST with a piece",
        "BulkMoveView.POST",
        "BulkInventoryView.POST",
        "BulkStockView.POST",
        "EntryMoveView.POST",
        "collections.CollectionViewSet.entries",
        "loans.LoanViewSet.create",
        "loans.LoanViewSet.lend",
        "loans.ReservationViewSet.create",
        "loans.ReservationViewSet.reserve",
        "loans.ReservationViewSet.lend",
        "loans.ReservationViewSet.lend without a request",
        "loans.ReservationViewSet.lend for another member",
        "loans.ReservationViewSet.lend of somebody who left",
        "loans.ReservationRequestViewSet.create",
        "loans.KitViewSet.create",
        "loans.KitViewSet.update",
        "loans.ChecklistViewSet.create for an entry",
        "purchases.DisposalListView.POST",
        "sales.EntryView.PUT",
        "sales.SellView.POST",
        "sales.SellCostView.POST",
        "sales.HoldsView.POST",
        "stocktake.StocktakeViewSet.create",
        "stocktake.StocktakeViewSet.mark_lost",
    ), "entry_archived"),
    "loans.ReservationViewSet.lend_several": "entries_not_available",
    "loans.ReservationViewSet.lend_several without a request": "entries_not_available",
    # Archiving refuses while something is held, so this is only after going back to an older version.
    **dict.fromkeys((
        "sales.HoldView.DELETE", "sales.SellHoldView.GET", "sales.SellHoldView.POST", "sales.SellHoldCostView.POST",
    ), "not_found"),
}
# Requests for something of a deleted entry that work all the same.
WORKS_FOR_TRASHED = {
    "collections.CollectionViewSet.remove_entries": "counts it as unchanged, like any entry that isn't in the collection",
    "label_printers.PrintJobViewSet.retrieve": "a record", "label_printers.PrintJobViewSet.cancel": "stops the printing",
    "loans.LoanViewSet.*": "what is lent has to come back",
    "loans.ApplicableChecklistView.GET of another member": "for giving it back",
    "purchases.*": "a record", "sales.UndoSaleView.POST": "a record", "sales.DeclineItemView.POST": "a record",
    "stocktake.*": "a record that shows it as deleted",
}
# Queries that join entries without a condition for the trash: {file:function: reason}.
KNOWN_JOINS = {
    "KitViewSet:dispatch": "the articles of a kit are loaded at once, current_items() leaves out the hidden ones",
    "inventory/pieces.py:_with_serial_number": "values of entries that the caller has looked up",
    "modules/collections/serializers.py:get_entries": "the rows come from CollectionTree, which uses current()",
    "modules/loans/checklists.py:open_problems": "problems of entries that the caller has looked up",
    "modules/loans/lending_provider.py:kits": "current_items() leaves them out",
    "modules/loans/views.py:get": "loans of the entry in the address",
    "modules/purchases/serializers.py:entry_data": "disposals of the entry in the address",
    "modules/purchases/views.py:get": "a record, current_entry decides about the link",
    "modules/sales/purchase_requests.py:load_states": "a record, RecordedEntryField decides about the link",
    "modules/sales/views.py:sale_data": "a record, RecordedEntryField decides about the link",
    "modules/stocktake/views.py:get_object": "the place, which has no link once it is in the trash",
    "modules/stocktake/views.py:list": "the place, which has no link once it is in the trash",
}
# Files that may use InventoryEntry.everything and with_archived, with the reason.
USES_ALL_ENTRIES = {
    "inventory/bulk.py": "contents and places that are hidden have to follow, and archived entries can be changed too",
    "inventory/bulk_inventory.py": "what is archived moves along, an identifier is taken also by a deleted entry",
    "inventory/bulk_views.py": "archived entries can be chosen by name",
    "inventory/deleting.py": "hidden contents go along",
    "inventory/duplicate.py": "an archived entry can be copied",
    "inventory/entry_events.py": "the history also tells what happened to hidden entries",
    "inventory/export_utils.py": "the export has archived entries, with their status",
    "inventory/import/homebox.py": "an identifier is taken also by a hidden entry",
    "inventory/lifecycle.py": "explains them",
    "inventory/management/commands/clean_photos.py": "hidden entries have photos too",
    "inventory/management/commands/uppercase_identifiers.py": "an identifier is taken also by a hidden entry",
    "inventory/models.py": "saving a hidden entry has to find itself, an identifier is taken also by a hidden entry",
    "inventory/pieces.py": "the caller has looked up the entry",
    "inventory/present.py": "archived entries are refused by name",
    "inventory/quick_changes.py": "writes the entry that the caller has looked up",
    "inventory/serializers.py": "archived contents come along to another inventory",
    "inventory/statuses.py": "archived entries get another status",
    "inventory/template_serializers.py": "an archived entry can be the source of a template",
    "inventory/trash.py": "the trash itself",
    "inventory/trash_views.py": "the trash itself",
    "inventory/views.py": "archived entries have a page and are found by their label",
    "modules/collections/rules.py": "a deleted entry keeps its tags, which decide about the rules",
    "modules/collections/views.py": "archived entries are refused by name",
    "modules/label_printers/queue.py": "labels of deleted entries aren't printed any more",
    "modules/label_printers/views.py": "a label of an archived entry can be printed from its page",
    "modules/loans/availability.py": "an open loan can be given back when its entry is hidden",
    "modules/loans/serializers.py": "archived entries are refused by name",
    "modules/loans/views.py": "the page of an archived entry shows its loans",
    "modules/publicpage/views.py": "members open the page of an archived entry",
    "modules/purchases/entry_filter.py": "the search decides which entries it shows",
    "modules/purchases/views.py": "purchases and disposals of an archived entry stay linked",
    "modules/sales/entry_filter.py": "the search decides which entries it shows",
    "modules/sales/purchase_requests.py": "locks what the caller has looked up",
    "modules/sales/views.py": "the page of an archived entry shows its sales",
    "modules/stocktake/checks.py": "an archived entry that is scanned is named",
    "modules/stocktake/tree.py": "what was given up during the stocktake stays in it",
    "modules/stocktake/views.py": "the page of an archived entry shows when it was counted",
    "openinvento/views.py": "photos and attachments of archived entries",
}


def listed(name, reasons):
    return any(name == known or known.endswith("*") and name.startswith(known[:-1]) for known in reasons)


def content_of(response):
    content = b"".join(response) if response.streaming else response.content
    if content.startswith(b"PK\x03\x04"):
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            return b"\n".join(name.encode() + b"\n" + archive.read(name) for name in archive.namelist())
    return content


class JoinWatcher:
    """Remembers where queries come from that join entries without asking whether they are in the trash."""

    _JOIN = re.compile(r'JOIN "inventory_inventoryentry"')

    def __init__(self):
        self.found = defaultdict(set)

    def __call__(self, execute, sql, params, many, context):
        if sql.startswith("SELECT") and self._JOIN.search(sql) and '"trashed_at" IS NULL' not in sql:
            for frame, _line in traceback.walk_stack(None):
                path = Path(frame.f_code.co_filename)
                if path.is_relative_to(BACKEND) and "tests" not in path.parts and "site-packages" not in path.parts:
                    name = frame.f_code.co_name
                    # A list of a view set has no line of its own in the backend, so it is named after its class.
                    where = type(frame.f_locals["self"]).__name__ if name == "dispatch" else path.relative_to(BACKEND)
                    self.found[f"{where}:{name}"].add(sql)
                    break
        return execute(sql, params, many, context)


class HiddenEntries(World):
    """One class for each test below, so that they run at the same time."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        instance = InstanceSettings.get_solo()
        instance.enabled_modules = [module.name for module in get_available_modules()]
        instance.save()
        cls.packed = InventoryEntry.objects.create(inventory=cls.inventory, type="article", name="Bit", parent=cls.area)
        Label.objects.create(entry=cls.article, code="0000000A")
        Barcode.objects.create(entry=cls.article, value="4006381333931", kind="ean")
        for examples in module_examples().values():
            examples.set_up(cls)
        entries = list(InventoryEntry.objects.filter(inventory=cls.inventory))
        cls.twins = {
            ARCHIVED: Twins(ARCHIVED, entries), TRASHED: Twins(TRASHED, entries, trashed_at=timezone.now()),
        }

    def setUp(self):
        super().setUp()
        self.user = self.users[InventoryRole.ADMIN]
        self.watcher = JoinWatcher()

    def cases_of(self, world):
        cases = {name: case for name, case in core_cases(world, self.user).items()}
        for module, examples in module_examples().items():
            cases.update({f"{module}.{name}": case for name, case in examples.cases(world, self.user).items()})
        return cases

    def reads(self):
        """All example requests that read, and those that only show more with other parameters."""
        about, area = f"inventory={self.inventory.pk}", self.area.pk
        found = {name: case for name, case in self.cases_of(self).items() if case.method == "get"}
        for name, query in {
            "of a place": f"parent={area}", "within a place": f"within={area}", "at the top": f"{about}&root=true",
            "with ancestors": f"{about}&include_ancestors=true", "of one type": f"{about}&type=article",
        }.items():
            found[f"InventoryEntryViewSet.list {name}"] = Case("read", "get", f"/api/entries/?{query}")
        for name, query in {
            "everything": "&type=article", "archived name": f"&q={NAMES[ARCHIVED]}", "deleted name": f"&q={NAMES[TRASHED]}",
        }.items():
            found[f"SearchView.GET {name}"] = Case("read", "get", f"/api/search/?{about}{query}&limit=100")
            found[f"SearchExportView.GET {name}"] = Case("read", "get", f"/api/search/export/?{about}{query}&columns=name")
        for module, examples in module_examples().items():
            for name, case in getattr(examples, "more_reads", lambda _world: {})(self).items():
                found[f"{module}.{name}"] = case
        return found

    def watched(self, case):
        with connection.execute_wrapper(self.watcher):
            return self.send(self.user, case)

    def pairs(self, state):
        """The example requests that are about an entry, each with the same request about its twin."""
        def text(case):
            return case.url + json.dumps(case.data, default=lambda value: type(value).__name__, sort_keys=True)

        there = self.cases_of(TwinWorld(self, self.twins[state]))
        for name, case in self.cases_of(self).items():
            if text(case) != text(there[name]):
                yield name, case, there[name]


class CanaryTests(HiddenEntries):
    def test_no_answer_shows_hidden_entries(self):
        for name, case in self.reads().items():
            response = self.watched(case)
            if response.status_code >= 400:
                self.assertEqual(response.status_code, case.status, name)
                continue
            content = content_of(response)
            for marks, state, allowed in (
                (MARKS[ARCHIVED], ARCHIVED, SHOWS_ARCHIVED), (MARKS[TRASHED], TRASHED, SHOWS_TRASHED),
                (MARKS_OF_PARTS[ARCHIVED], "parts of archived", SHOWS_ARCHIVED),
                (MARKS_OF_PARTS[TRASHED], "parts of trashed", {**SHOWS_TRASHED, **NAMES_PIECES_OF_TRASHED}),
            ):
                found = next((mark for mark in marks if mark in content), None)
                if found and not listed(name, allowed):
                    with self.subTest(request=name, shows=state):
                        at = content.index(found)
                        self.fail(content[max(at - 100, 0):at + 60])


class ArchivedTwinTests(HiddenEntries):
    def test_an_archived_entry_answers_like_an_active_one(self):
        for name, case, twin in self.pairs(ARCHIVED):
            with self.subTest(request=name):
                expected, response = self.watched(case).status_code, self.watched(twin)
                if name in REFUSES_ARCHIVED:
                    self.assertEqual(response.json().get("code"), REFUSES_ARCHIVED[name])
                else:
                    self.assertEqual(response.status_code, expected, getattr(response, "data", None))


class TrashedTwinTests(HiddenEntries):
    def test_a_deleted_entry_is_not_there(self):
        for name, _case, twin in self.pairs(TRASHED):
            if listed(name, WORKS_FOR_TRASHED):
                continue
            with self.subTest(request=name):
                response = self.watched(twin)
                gone = response.status_code == 409 and response.json()["code"].endswith("article_gone")
                self.assertTrue(gone or response.status_code in (400, 404), getattr(response, "data", None))


class JoinTests(HiddenEntries):
    def test_every_join_with_entries_is_known(self):
        for case in self.reads().values():
            self.watched(case)
        unknown = {where: min(found)[-600:] for where, found in self.watcher.found.items() if where not in KNOWN_JOINS}
        self.assertFalse(unknown, "add visible() from inventory/lifecycle.py, or the reason to KNOWN_JOINS")


class DirectUseTests(SimpleTestCase):
    def test_only_known_files_ask_for_hidden_entries(self):
        use = re.compile(r'\.(everything|with_archived)\b|manager="(everything|with_archived)"')
        found = {
            str(path.relative_to(BACKEND)) for path in BACKEND.rglob("*.py")
            if "tests" not in path.parts and ".venv" not in path.parts and use.search(path.read_text())
        }
        self.assertEqual(sorted(found - USES_ALL_ENTRIES.keys()), [], "needs a reason in USES_ALL_ENTRIES")
        self.assertEqual(sorted(USES_ALL_ENTRIES.keys() - found), [], "doesn't use them any more")
