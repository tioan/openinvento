"""One request for every route of this module, see account_auth/tests/tests_role_routes.py."""

from datetime import timedelta

from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from account_auth.tests.tests_role_routes import Case, png
from inventory.models import InventoryEntry
from modules.loans.models import Kit

from ..models import Collection, LoanRequest

WITHOUT_ROLE = {
    "CollectionAdministrationView": "instance administrators",
    "CollectionOwnerView": "instance administrators",
    "PublicCollectionView": "visitors, without an account",
    "PublicCoverView": "visitors, without an account",
    "PublicEntryImageView": "visitors, without an account",
    "PublicEntryRequestView": "visitors, without an account",
    "PublicRequestsView": "visitors, without an account",
    "PublicEntryBusyView": "visitors, without an account",
    "PublicKitBusyView": "visitors, without an account",
    "PublicRequestStatusView": "visitors, without an account",
}


def set_up(world):
    world.tent = InventoryEntry.objects.create(inventory=world.inventory, type="article", name="Tent", quantity=20)
    world.camping = Kit.objects.create(inventory=world.inventory, name="Camping")
    world.camping.items.create(entry=world.tent, quantity=1)
    world.other_kit = Kit.objects.create(inventory=world.inventory, name="Hiking")
    world.other_kit.items.create(entry=world.tent, quantity=1)
    world.collections, world.loan_requests, world.declined_requests = {}, {}, {}
    # Everybody owns one, also those whose role isn't enough for that any more. None is somebody who left.
    for user in (*world.users.values(), world.member, None):
        key = user and user.pk
        collection = Collection.objects.create(
            inventory=world.inventory, name="Outdoor", owner=user, is_public=True, public_token=f"collection-{key}",
            requests_enabled=True, cover=ContentFile(png(), name="cover.png"),
        )
        collection.items.create(entry=world.tent)
        collection.kit_items.create(kit_id=world.camping.pk)
        world.collections[key] = collection
        for requests, status in ((world.loan_requests, "open"), (world.declined_requests, "declined")):
            requests[key] = LoanRequest.objects.create(
                collection=collection, name="Visitor", email="visitor@example.org", retention_days=30, status=status,
                token_hash=f"{status}-{key}", closed_at=None if status == "open" else timezone.now(),
            )
            requests[key].items.create(
                entry=world.tent, entry_name="Tent", starts_on=timezone.localdate(),
                ends_on=timezone.localdate() + timedelta(days=1),
            )


def cases(world, user):
    own = user.pk if user.pk in world.collections else world.member.pk
    collections = "/api/collections/"
    about = f"{collections}{world.collections[own].pk}/"
    left = f"{collections}{world.collections[None].pk}/"
    request, declined = (f"{about}requests/{found[own].pk}/" for found in (world.loan_requests, world.declined_requests))
    new = {"inventory": str(world.inventory.pk), "name": "Winter"}
    drill, tent = str(world.article.pk), f"{about}entries/{world.tent.pk}/"
    kit = f"{about}kits/{world.camping.pk}/"
    return {
        "CollectionViewSet.list": Case("read", "get", collections, for_everybody=True),
        "CollectionViewSet.defaults": Case("read", "get", f"{collections}defaults/?inventory={world.inventory.pk}"),
        "CollectionViewSet.retrieve": Case("read", "get", about),
        "CollectionViewSet.create": Case("edit", "post", collections, new),
        "CollectionViewSet.update": Case("edit", "put", about, new),
        "CollectionViewSet.partial_update": Case("edit", "patch", about, {"name": "Winter"}),
        "CollectionViewSet.destroy": Case("edit", "delete", about),
        "CollectionViewSet.entries": Case("edit", "post", f"{about}entries/", {"entries": [drill]}),
        "CollectionViewSet.remove_entries": Case("edit", "post", f"{about}entries/remove/", {"entries": [str(world.tent.pk)]}),
        "CollectionViewSet.remove_entry": Case("edit", "delete", tent),
        "CollectionViewSet.update_entry": Case("edit", "patch", tent, {"hidden": True}),
        "CollectionViewSet.update_entry showing it": Case("publish", "patch", tent, {"hidden": False}),
        "CollectionViewSet.update_entry with its own note": Case(
            "publish", "patch", tent, {"own_note": True, "public_note": "Deposit"},
        ),
        "CollectionViewSet.kits": Case("edit", "post", f"{about}kits/", {"kits": [world.other_kit.pk]}),
        "CollectionViewSet.kit_candidates": Case("read", "get", f"{about}kits/candidates/"),
        "CollectionViewSet.remove_kit": Case("edit", "delete", kit),
        "CollectionViewSet.update_kit": Case("edit", "patch", kit, {"hidden": True}),
        "CollectionViewSet.update_kit showing it": Case("publish", "patch", kit, {"hidden": False}),
        "CollectionViewSet.update_kit with its own note": Case(
            "publish", "patch", kit, {"own_note": True, "public_note": "Deposit"},
        ),
        "CollectionViewSet.public": Case("edit", "delete", f"{about}public/"),
        "CollectionViewSet.public switching it on": Case("publish", "put", f"{about}public/"),
        "CollectionViewSet.new_public_link": Case("publish", "post", f"{about}public/new-link/"),
        "CollectionViewSet.filter_settings": Case("edit", "patch", f"{about}public/filters/", {"show_manufacturer": False}),
        "CollectionViewSet.filter_settings showing more": Case(
            "publish", "patch", f"{about}public/filters/", {"show_manufacturer": True},
        ),
        "CollectionViewSet.view_settings": Case("edit", "patch", f"{about}public/view/", {"start_view": "table"}),
        "CollectionViewSet.view_settings showing more": Case(
            "publish", "patch", f"{about}public/view/", {"group_identical": True},
        ),
        "CollectionViewSet.request_settings": Case("edit", "patch", f"{about}public/requests/", {"requests_enabled": False}),
        "CollectionViewSet.request_settings showing more": Case(
            "publish", "patch", f"{about}public/requests/", {"requests_enabled": True, "period_info": "none"},
        ),
        "CollectionViewSet.transfer": Case("edit", "post", f"{about}transfer/", {"owner": str(world.member.uuid)}),
        "CollectionViewSet.take_over": Case("edit", "post", f"{left}take-over/", {}),
        # Not the own one: the other examples delete its file.
        "CollectionViewSet.cover": Case("read", "get", f"{left}cover/"),
        "CollectionViewSet.cover DELETE": Case("edit", "delete", f"{about}cover/"),
        "CollectionViewSet.cover PUT": Case(
            "edit", "put", f"{about}cover/",
            {"cover": SimpleUploadedFile("cover.png", png(), content_type="image/png")}, "multipart",
        ),
        "CollectionViewSet.requests": Case("edit", "get", f"{about}requests/"),
        "CollectionViewSet.accept_request": Case("edit", "post", f"{request}accept/", {}),
        "CollectionViewSet.decline_request": Case("edit", "post", f"{request}decline/", {}),
        "CollectionViewSet.delete_request": Case("edit", "delete", declined),
    }
