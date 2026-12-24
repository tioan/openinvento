"""One request for every route of this module, see account_auth/tests/tests_role_routes.py."""

from django.core.files.base import ContentFile

from account_auth.tests.tests_role_routes import Case
from inventory.models import InventoryEntry, Piece

from ..models import (
    Disposal,
    MemberAccess,
    Purchase,
    PurchaseSettings,
    Receipt,
    ReplacementValue,
)

WITHOUT_ROLE = {}


def set_up(world):
    inventory, member = world.inventory, world.member
    # Everybody may record as far as the settings go, so only the role refuses.
    world.purchase_settings = PurchaseSettings.objects.create(
        inventory=inventory, currency="EUR", owner=member, all_members=MemberAccess.RECORD,
    )
    world.bought = InventoryEntry.objects.create(inventory=inventory, type="article", name="Saw", quantity=9)
    world.bought_piece = Piece.objects.create(entry=world.bought, serial_number="SAW-1")
    world.purchase = Purchase.objects.create(inventory=inventory, shop="Example Shop", currency="EUR")
    lines = world.purchase.lines
    world.line = lines.create(entry=world.bought, entry_name="Saw", quantity=5, amount="50.00")
    world.other_line = lines.create(entry=world.bought, entry_name="Saw", quantity=1, amount="10.00", position=1)
    world.purchased_piece = world.line.pieces.create(
        piece=Piece.objects.create(entry=world.bought, serial_number="SAW-2"), serial_number="SAW-2",
    )
    world.returned = world.line.returns.create(quantity=1)
    world.receipt = Receipt(purchase=world.purchase, file=ContentFile(b"%PDF-1.4", name="receipt.pdf"))
    world.receipt.save()
    world.disposal = Disposal.objects.create(
        inventory=inventory, entry=world.bought, entry_name="Saw", quantity=1, reason="broken",
        disposed_on="2026-01-01", received_currency="EUR",
    )
    ReplacementValue.objects.create(inventory=inventory, entry=world.bought, amount="12.00", currency="EUR")


def cases(world, user):
    # There is one owner. The cases of a user are only used until those of the next one are made.
    if user in world.users.values():
        PurchaseSettings.objects.filter(pk=world.purchase_settings.pk).update(owner=user)
    about = f"/api/purchases/inventories/{world.inventory.pk}/"
    purchase = f"/api/purchases/purchases/{world.purchase.pk}/"
    line = f"/api/purchases/lines/{world.line.pk}/"
    receipt = f"/api/purchases/receipts/{world.receipt.pk}/"
    disposal = f"/api/purchases/disposals/{world.disposal.pk}/"
    entry = f"/api/purchases/entries/{world.bought.pk}/"
    new_line = {"kind": "document", "entry": str(world.bought.pk), "quantity": 1, "amount": "5.00"}
    return {
        "SettingsView.GET": Case("read", "get", about),
        "SettingsView.POST": Case("admin", "post", about, {"currency": "EUR"}, status=409),
        "SettingsView.PATCH": Case("edit", "patch", about, {"all_members": "see"}),
        "TransferView.POST": Case("edit", "post", f"{about}transfer/", {"user": str(world.member.uuid)}),
        "TakeOverView.POST": Case("edit", "post", f"{about}take-over/", {}, status=409),
        "PurchaseListView.GET": Case("read", "get", f"{about}purchases/"),
        "PurchaseListView.POST": Case("edit", "post", f"{about}purchases/", {"shop": "Shop", "lines": [new_line]}),
        "InventoryValueView.GET": Case("read", "get", f"{about}value/"),
        "ValuedArticlesView.GET": Case("read", "get", f"{about}value/articles/?note=without_price"),
        "ReportView.GET": Case("read", "get", f"{about}report/?file=csv"),
        "ExportView.GET": Case("read", "get", f"{about}export/?file=csv"),
        "ChangeListView.GET": Case("read", "get", f"{about}changes/"),
        "DisposalListView.GET": Case("read", "get", f"{about}disposals/"),
        "DisposalListView.POST": Case("edit", "post", f"{about}disposals/", {
            "entry": str(world.bought.pk), "quantity": 1, "reason": "broken", "disposed_on": "2026-01-02",
        }),
        "DisposalView.PATCH": Case("edit", "patch", disposal, {"note": "Dropped"}),
        "DisposalView.DELETE": Case("edit", "delete", disposal),
        "DisposalValueView.POST": Case("edit", "post", f"{disposal}value/"),
        "PurchaseView.GET": Case("read", "get", purchase),
        "PurchaseView.PATCH": Case("edit", "patch", purchase, {"note": "Sharp"}),
        "PurchaseView.DELETE": Case("edit", "delete", purchase),
        # Only in a commercial inventory.
        "CancelView.POST": Case("edit", "post", f"{purchase}cancel/", {"reason": "Twice"}, status=409),
        "LineListView.POST": Case("edit", "post", f"{purchase}lines/", new_line),
        "LineView.DELETE": Case("edit", "delete", f"/api/purchases/lines/{world.other_line.pk}/"),
        "LinePieceListView.POST": Case("edit", "post", f"{line}pieces/", {"pieces": [{"piece": str(world.bought_piece.pk)}]}),
        "LinePieceView.PATCH": Case(
            "edit", "patch", f"/api/purchases/pieces/{world.purchased_piece.pk}/", {"warranty_until": "2028-01-01"},
        ),
        "LinePieceView.DELETE": Case("edit", "delete", f"/api/purchases/pieces/{world.purchased_piece.pk}/"),
        "ReturnListView.POST": Case("edit", "post", f"{line}returns/", {"quantity": 1, "remove_stock": False}),
        "ReturnView.DELETE": Case("edit", "delete", f"/api/purchases/returns/{world.returned.pk}/"),
        "ReceiptListView.POST": Case("edit", "post", f"{purchase}receipts/", {"link": "https://shop.example/1"}),
        "ReceiptView.GET": Case("read", "get", receipt),
        # Only in a commercial inventory.
        "ReceiptView.PATCH": Case("edit", "patch", receipt, {"replaced": True}, status=409),
        "ReceiptView.DELETE": Case("edit", "delete", receipt),
        "EntryView.GET": Case("read", "get", entry),
        "EntryValueView.GET": Case("read", "get", f"{entry}value/"),
        "ReplacementValueView.PUT": Case("edit", "put", f"{entry}replacement-value/", {"amount": "13.00"}),
        "ReplacementValueView.DELETE": Case("edit", "delete", f"{entry}replacement-value/"),
    }
