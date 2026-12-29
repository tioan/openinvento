"""One request for every route of this module, see account_auth/tests/tests_role_routes.py."""

from account_auth.tests.tests_role_routes import Case
from inventory.models import InventoryEntry, Piece

from .. import checking, correcting, missing
from ..models import Stocktake

WITHOUT_ROLE = {}


def set_up(world):
    inventory, member = world.inventory, world.member

    def create(type_, name, parent=None, **fields):
        return InventoryEntry.objects.create(inventory=inventory, type=type_, name=name, parent=parent, **fields)

    world.attic, world.cellar = create("area", "Attic"), create("area", "Cellar")
    world.lamp, world.missing_lamp, world.lost_lamp, world.counted_lamp = (
        create("article", name, world.attic, quantity=4) for name in ("Lamp", "Missing", "Lost", "Counted")
    )
    world.gone_lamp = Piece.objects.create(entry=world.counted_lamp, serial_number="L-1", gone_at="2026-01-01T00:00Z")
    world.stocktake = checking.start(inventory, world.attic.pk, "Spring", member, anyway=False)
    correcting.count(world.stocktake, world.counted_lamp.pk, 3, member)
    missing.mark_lost(world.stocktake, [world.lost_lamp.pk], member)
    world.old_stocktake = Stocktake.objects.create(inventory=inventory, name="Old", started_by=member)


def cases(world, user):
    one = f"/api/stocktake/stocktakes/{world.stocktake.pk}/"

    def post(path, **data):
        return Case("edit", "post", f"{one}{path}/", data)

    lamp, missing_lamp, lost, counted = (
        str(entry.pk) for entry in (world.lamp, world.missing_lamp, world.lost_lamp, world.counted_lamp)
    )
    cellar = str(world.cellar.pk)
    return {
        "StocktakeViewSet.list": Case("read", "get", f"/api/stocktake/stocktakes/?inventory={world.inventory.pk}", for_everybody=True),
        "StocktakeViewSet.can_start": Case("read", "get", f"/api/stocktake/stocktakes/can-start/?inventory={world.inventory.pk}"),
        "StocktakeViewSet.create": Case(
            "edit", "post", "/api/stocktake/stocktakes/", {"inventory": str(world.inventory.pk), "place": cellar},
        ),
        "StocktakeViewSet.retrieve": Case("read", "get", one),
        "StocktakeViewSet.partial_update": Case("edit", "patch", one, {"name": "Summer"}),
        "StocktakeViewSet.destroy": Case("admin", "delete", f"/api/stocktake/stocktakes/{world.old_stocktake.pk}/"),
        "StocktakeViewSet.lines": Case("read", "get", f"{one}lines/"),
        "StocktakeViewSet.csv": Case("read", "get", f"{one}csv/"),
        "StocktakeViewSet.found": post("found", entries=[lamp]),
        "StocktakeViewSet.not_found": post("not-found", entry=lamp),
        "StocktakeViewSet.move": post("move", entry=lamp, parent=cellar),
        "StocktakeViewSet.count": post("count", entry=lamp, counted=3),
        "StocktakeViewSet.undo_count": post("count/undo", entry=counted),
        "StocktakeViewSet.piece_back": post("piece-back", entry=counted, piece=str(world.gone_lamp.pk)),
        "StocktakeViewSet.move_missing": post("missing/move", entries=[missing_lamp], parent=cellar),
        "StocktakeViewSet.mark_lost": post("missing/lost", entries=[missing_lamp]),
        "StocktakeViewSet.undo_lost": post("missing/lost/undo", entry=lost),
        "StocktakeViewSet.finish": post("finish"),
        "EntryChecksView.GET": Case("read", "get", f"/api/stocktake/entries/{lamp}/"),
    }
