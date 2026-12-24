"""One request for every route of this module, see account_auth/tests/tests_role_routes.py."""

from django.utils import timezone

from account_auth.tests.tests_role_routes import Case
from inventory.models import InventoryEntry
from modules.loans.models import Kit
from modules.public_links import generate_public_token

from .. import stock
from ..models import KitOffer, Offer, PurchaseRequest, SalesSettings

WITHOUT_ROLE = {
    "PublicSalesView": "visitors, without an account",
    "PublicImageView": "visitors, without an account",
    "CountView": "visitors, without an account",
    "AskView": "visitors, without an account",
    "RequestStatusView": "visitors, without an account",
}


def set_up(world):
    inventory, member = world.inventory, world.member
    world.sales = SalesSettings.objects.create(
        inventory=inventory, currency="EUR", is_public=True, public_token=generate_public_token(), owner=member, requests_enabled=True,
    )
    create = InventoryEntry.objects.create
    world.clamp = create(inventory=inventory, type="article", name="Clamp", quantity=20)
    world.unsold = create(inventory=inventory, type="article", name="Vice", quantity=5)
    for entry in (world.clamp, world.unsold):
        Offer.objects.create(entry=entry, inventory=inventory, price="5.00")
    world.clamps, world.vices = (Kit.objects.create(inventory=inventory, name=name) for name in ("Clamps", "Vices"))
    for kit in (world.clamps, world.vices):
        kit.items.create(entry=world.clamp, quantity=1)
        KitOffer.objects.create(kit_id=kit.pk, inventory=inventory, name=kit.name, price="5.00")
    world.hold = stock.hold(world.clamp.pk, inventory.pk, member, 1)
    world.sale = stock.sell(world.clamp.pk, inventory.pk, member, 1, "5.00")
    world.purchase_request, world.declined_purchase_request = (
        PurchaseRequest.objects.create(
            inventory=inventory, name="Visitor", email="visitor@example.org", retention_days=30, status=status,
            token_hash=f"purchase-{status}", closed_at=closed_at,
        )
        for status, closed_at in (("open", None), ("declined", timezone.now()))
    )
    world.purchase_request.items.create(entry=world.clamp, entry_name="Clamp", currency="EUR")
    world.declined_purchase_request.items.create(entry=world.clamp, entry_name="Clamp", decision="declined")


def cases(world, user):
    # There is one owner. The cases of a user are only used until those of the next one are made.
    if user in world.users.values():
        SalesSettings.objects.filter(pk=world.sales.pk).update(owner=user)
    about = f"/api/sales/inventories/{world.inventory.pk}/"
    entry, unsold = (f"/api/sales/entries/{found.pk}/" for found in (world.clamp, world.unsold))
    kit, unsold_kit = (f"/api/sales/kits/{found.pk}/" for found in (world.clamps, world.vices))
    held, sale = f"/api/sales/holds/{world.hold.pk}/", f"/api/sales/sales/{world.sale.pk}/"
    request, declined = (
        f"/api/sales/requests/{found.pk}/" for found in (world.purchase_request, world.declined_purchase_request)
    )
    sold = {"quantity": 1, "price": "5.00"}
    return {
        "SettingsView.GET": Case("read", "get", about),
        "SettingsView.PATCH": Case("edit", "patch", about, {"requests_enabled": False}),
        "SettingsView.PATCH showing more": Case("publish", "patch", about, {"description": "Moving out"}),
        "PublicLinkView.PUT": Case("publish", "put", f"{about}public/"),
        "PublicLinkView.DELETE": Case("edit", "delete", f"{about}public/"),
        "NewLinkView.POST": Case("publish", "post", f"{about}public/new-link/"),
        "TransferView.POST": Case("edit", "post", f"{about}transfer/", {"owner": str(world.member.uuid)}),
        "TakeOverView.POST": Case("edit", "post", f"{about}take-over/", {}, status=409),
        "OfferListView.GET": Case("read", "get", f"{about}offers/"),
        "SaleListView.GET": Case("read", "get", f"{about}sales/"),
        "KitListView.GET": Case("read", "get", f"{about}kits/"),
        "ViewCountsView.GET": Case("read", "get", f"{about}views/"),
        "ViewCountsView.DELETE": Case("publish", "delete", f"{about}views/"),
        "EntryView.GET": Case("read", "get", entry),
        "EntryView.PUT": Case("edit", "put", entry, {"price": "6.00"}),
        "EntryView.DELETE": Case("edit", "delete", unsold),
        "SellView.GET": Case("edit", "get", f"{entry}sell/"),
        "SellView.POST": Case("edit", "post", f"{entry}sell/", sold),
        "SellCostView.POST": Case("edit", "post", f"{entry}sell/cost/", {"quantity": 1}),
        "HoldsView.POST": Case("edit", "post", f"{entry}holds/", {"quantity": 1}),
        "KitView.PUT": Case("edit", "put", kit, {"price": "6.00"}),
        "KitView.DELETE": Case("edit", "delete", unsold_kit),
        "SellKitView.GET": Case("edit", "get", f"{kit}sell/"),
        "SellKitView.POST": Case("edit", "post", f"{kit}sell/", sold),
        "SellKitCostView.POST": Case("edit", "post", f"{kit}sell/cost/", {"quantity": 1}),
        "KitHoldsView.POST": Case("edit", "post", f"{kit}holds/", {"quantity": 1}),
        "HoldView.DELETE": Case("edit", "delete", held),
        "SellHoldView.GET": Case("edit", "get", f"{held}sell/"),
        "SellHoldView.POST": Case("edit", "post", f"{held}sell/", sold),
        "SellHoldCostView.POST": Case("edit", "post", f"{held}sell/cost/", {"quantity": 1}),
        "UndoSaleView.POST": Case("edit", "post", f"{sale}undo/"),
        # The examples of purchases let everybody see them.
        "CostView.POST": Case("edit", "post", f"{sale}cost/"),
        "RequestListView.GET": Case("edit", "get", f"{about}requests/"),
        "DeclineItemView.POST": Case("edit", "post", f"{about}requests/decline-item/", {"entry": str(world.clamp.pk)}),
        "RequestView.DELETE": Case("edit", "delete", declined),
        "AcceptView.POST": Case("edit", "post", f"{request}accept/", {}),
        "DeclineView.POST": Case("edit", "post", f"{request}decline/", {}),
    }
