from datetime import timedelta
from typing import ClassVar

from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.http import content_disposition_header
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from account_auth import roles
from account_auth.api_key_scopes import READ_WRITE
from account_auth.authentication import StandardOrAPIKeyAuthMixin
from account_auth.profile_images import ProfileImages
from account_auth.role_views import InventoryAccessMixin
from inventory.days import day_of
from inventory.models import InventoryEntry
from inventory.params import validate_inventory_uuid_param
from modules.losses import may_record_losses
from modules.module_settings import get_module_setting
from openinvento.api_errors import invalid_parameter, required_parameter

from .checking import finish, is_elsewhere, mark_found, mark_not_found, start
from .checks import PlaceChecks, last_found, last_missing
from .correcting import count, move, piece_back, undo_count
from .missing import mark_lost, move_missing, undo_lost
from .models import CHECKED_TYPES, Line, Stocktake
from .result_csv import result_csv
from .serializers import (
    CountSerializer,
    EntriesSerializer,
    EntrySerializer,
    FoundSerializer,
    MoveEntrySerializer,
    MoveMissingSerializer,
    Overview,
    PieceSerializer,
    RenameSerializer,
    StartSerializer,
    lines_data,
    person,
    stocktake_data,
)
from .tree import Tree

# A change gets its time a moment before others can see it. Sending a few lines twice does no harm.
OVERLAP = timedelta(seconds=10)


def running_action(inventory):
    """What starting and finishing needs: only Admins do it if the inventory says so."""
    return "admin" if get_module_setting("stocktake", "only_admins_start", inventory=inventory) else "edit"


def may_run(user, inventory):
    return roles.may(user, inventory, running_action(inventory))


class StocktakeViewSet(StandardOrAPIKeyAuthMixin, InventoryAccessMixin, viewsets.GenericViewSet):
    """Stocktakes of the inventories the user is a member of. ?inventory=<uuid> lists those of one inventory.

    A finished one can only be renamed and deleted: everything else answers 409 stocktake_finished.
    """

    api_key_scope = READ_WRITE
    required_action: ClassVar[dict[str, str]] = {"GET": "read", "destroy": "admin", "*": "edit"}
    permission_classes = (IsAuthenticated,)
    lookup_value_converter = "uuid"

    def get_queryset(self):
        return (
            Stocktake.objects.filter(inventory__in=self.get_accessible_inventories())
            .select_related("inventory", "started_by", "finished_by")
        )

    def get_object(self):
        return self.require_role(super().get_object())

    def require_may_run(self, inventory):
        self.require_role(inventory, running_action(inventory))

    def read(self, serializer_class):
        serializer = serializer_class(data=self.request.data)
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data

    def answer(self, stocktake, status=200):
        can_finish = may_run(self.request.user, stocktake.inventory)
        return Response(stocktake_data(stocktake, Overview(stocktake).counts(), can_finish, ProfileImages(self.request)), status=status)

    def list(self, request):
        inventory = validate_inventory_uuid_param(request.query_params.get("inventory"))
        if inventory is None:
            raise required_parameter("inventory")
        # All of them are in the same inventory, or there are none.
        can_finish = may_run(request.user, inventory)
        # Without a look at each entry, so what is lent out or moved away counts as missing while one is running.
        expected = Q(lines__expected=True)
        not_found = expected & Q(lines__found_at=None)
        rows = self.get_queryset().filter(inventory=inventory).annotate(
            expected=Count("lines", filter=expected),
            found=Count("lines", filter=expected & Q(lines__found_at__isnull=False)),
            unexpected=Count("lines", filter=Q(lines__expected=False)),
            missing=Count("lines", filter=not_found & Q(lines__lost_at=None, lines__outcome__in=("", Line.Outcome.MISSING))),
            lost=Count("lines", filter=not_found & Q(lines__lost_at__isnull=False)),
            # Django leaves out the ordering of the model in a query that counts.
        ).order_by(*Stocktake._meta.ordering)
        images = ProfileImages(request)
        return Response([
            stocktake_data(row, {name: getattr(row, name) for name in ("expected", "found", "unexpected", "missing", "lost")}, can_finish, images)
            for row in rows
        ])

    @action(detail=False, url_path="can-start")
    def can_start(self, request):
        """Whether this person may start one in ?inventory=<uuid>, which can be for Admins only."""
        inventory = validate_inventory_uuid_param(request.query_params.get("inventory"))
        if inventory is None:
            raise required_parameter("inventory")
        return Response({"can_start": may_run(request.user, self.get_inventory(request, inventory))})

    def create(self, request):
        data = self.read(StartSerializer)
        inventory = self.get_inventory(request, data["inventory"])
        self.require_may_run(inventory)
        return self.answer(start(inventory, data["place"], data["name"].strip(), request.user, data["anyway"]), status=201)

    def retrieve(self, request, pk):
        return self.answer(self.get_object())

    def partial_update(self, request, pk):
        stocktake = self.get_object()
        stocktake.name = self.read(RenameSerializer)["name"]
        stocktake.save(update_fields=("name",))
        return self.answer(stocktake)

    def destroy(self, request, pk):
        self.get_object().delete()
        return Response(status=204)

    @action(detail=True)
    def lines(self, request, pk):
        """The list. With ?since=<as_of of the last answer>, only the lines that could have changed since then.

        Then states has the state of all lines that nobody has found and that aren't open, by their ID, and unexpected
        the IDs of all unexpected lines. Both can change without a change of the line. full says whether all lines are in the
        answer, which is also the case when a place was changed. records_losses says whether what this person marks as lost
        is also recorded by another module.
        """
        as_of = timezone.now() - OVERLAP
        stocktake = self.get_object()
        since = None
        if request.query_params.get("since"):
            try:
                since = parse_datetime(request.query_params["since"])
            except ValueError:
                since = None
            if since is None or timezone.is_naive(since):
                raise invalid_parameter("since")
        overview = Overview(stocktake)
        lines, full = overview.lines, True
        # Another name or place of a box also changes where its contents are.
        if since and stocktake.finished_at is None and not any(
            entry.type != "article" and entry.updated_at >= since for entry in overview.tree.entries.values()
        ):
            full = False
            changed = {entry.pk for entry in overview.tree.entries.values() if entry.updated_at >= since}
            lines = [line for line in lines if line.updated_at >= since or line.entry_id in changed]
        return Response({
            "as_of": as_of,
            "full": full,
            "stocktake": stocktake_data(stocktake, overview.counts(), may_run(request.user, stocktake.inventory), ProfileImages(request)),
            "lines": overview.data(lines),
            "states": {pk: state for pk, state in overview.states.items() if state != "open"},
            "unexpected": [line.pk for line in overview.lines if not line.expected],
            "records_losses": stocktake.finished_at is None and may_record_losses(request.user, stocktake.inventory_id),
        })

    @action(detail=True, methods=["post"])
    def found(self, request, pk):
        """Tick entries off: {"entries": [<uuid>], "seen_in": <uuid or null>, "how": "scan", "hand" or "place"}.

        already says that an entry was ticked off before, then its line is as it was. elsewhere compares it with seen_in
        of this request.
        """
        stocktake, data = self.get_object(), self.read(FoundSerializer)
        results, tree = mark_found(stocktake, data["entries"], data["seen_in"], data["how"], request.user)
        lines = lines_data([line for line, _ in results], tree)
        return Response({"results": [
            {"line": line, "already": already, "elsewhere": is_elsewhere(row.entry_id, data["seen_in"], tree)}
            for line, (row, already) in zip(lines, results, strict=True)
        ]})

    @action(detail=True, methods=["post"], url_path="not-found")
    def not_found(self, request, pk):
        """Take a tick back: {"entry": <uuid>}. The line is null if the entry wasn't on the list.

        409 stocktake_undo_first if it was moved or counted since then.
        """
        stocktake = self.get_object()
        line = mark_not_found(stocktake, self.read(EntrySerializer)["entry"])
        if line is None:
            return Response({"line": None})
        overview = Overview(stocktake)
        return Response({"line": overview.data([line])[0]})

    def corrected(self, correction):
        return Response({"line": lines_data([correction.line], correction.tree)[0]})

    @action(detail=True, methods=["post"])
    def move(self, request, pk):
        """Move an entry with everything in it: {"entry": <uuid>, "parent": <uuid or null>, "expected_parent": <uuid or null>}.

        It is ticked off with it. Moving it back to moved.from of its line undoes it. With expected_parent, which is
        optional, it only moves if it is there now; otherwise the answer is 409 entry_moved_meanwhile.
        """
        stocktake, data = self.get_object(), self.read(MoveEntrySerializer)
        return self.corrected(move(stocktake, data.pop("entry"), data.pop("parent"), request.user, **data))

    @action(detail=True, methods=["post"])
    def count(self, request, pk):
        """Set how many pieces of an article are here: {"entry": <uuid>, "counted": 7, "previous": null, "expected": 8, "gone": []}.

        previous is the count of the line that the person sees, or null. If somebody else has counted in between, the answer
        is 409 stocktake_counted_meanwhile with their name and number. expected, which is optional, is now.here of the
        line. If it isn't true any more, the answer is 409 stocktake_stock_changed with the right number. gone names recorded
        pieces that are missing. The same count again changes nothing. 409 stocktake_undo_first if it was marked as lost.
        """
        stocktake, data = self.get_object(), self.read(CountSerializer)
        return self.corrected(count(stocktake, data.pop("entry"), data.pop("counted"), request.user, **data))

    @action(detail=True, methods=["post"], url_path="count/undo")
    def undo_count(self, request, pk):
        """Take back what the count of an article changed: {"entry": <uuid>}."""
        return self.corrected(undo_count(self.get_object(), self.read(EntrySerializer)["entry"], request.user))

    @action(detail=True, methods=["post"], url_path="piece-back")
    def piece_back(self, request, pk):
        """A recorded piece that is marked as gone is there: {"entry": <uuid>, "piece": <uuid>}. Raises the stock."""
        stocktake, data = self.get_object(), self.read(PieceSerializer)
        return self.corrected(piece_back(stocktake, data["entry"], data["piece"], request.user))

    def handled(self, stocktake, missing):
        """The lines of missing entries after a change. skipped names those that somebody found or changed meanwhile."""
        skipped = [str(line.entry_uuid) for line in missing.skipped]
        overview = Overview(stocktake)
        entries = {line.pk for line in (*missing.lines, *missing.skipped)}
        return Response({"lines": overview.data([line for line in overview.lines if line.pk in entries]), "skipped": skipped})

    @action(detail=True, methods=["post"], url_path="missing/move")
    def move_missing(self, request, pk):
        """Move entries that nobody has found: {"entries": [<uuid>], "parent": <uuid or null>, "expected_parent": <uuid or null>}.

        Unlike move, it doesn't tick them off. Moving one back to moved.from undoes it.
        """
        stocktake, data = self.get_object(), self.read(MoveMissingSerializer)
        return self.handled(stocktake, move_missing(stocktake, data.pop("entries"), data.pop("parent"), request.user, **data))

    @action(detail=True, methods=["post"], url_path="missing/lost")
    def mark_lost(self, request, pk):
        """Give articles up that nobody has found: {"entries": [<uuid>]}. Their stock falls to what is lent out."""
        stocktake = self.get_object()
        return self.handled(stocktake, mark_lost(stocktake, self.read(EntriesSerializer)["entries"], request.user))

    @action(detail=True, methods=["post"], url_path="missing/lost/undo")
    def undo_lost(self, request, pk):
        """An article isn't lost after all: {"entry": <uuid>}. Its pieces are back in the stock.

        409 stocktake_loss_recorded if another module has recorded the loss and this person may not do that.
        """
        stocktake = self.get_object()
        return self.handled(stocktake, undo_lost(stocktake, self.read(EntrySerializer)["entry"], request.user))

    @action(detail=True, methods=["post"])
    def finish(self, request, pk):
        stocktake = self.get_object()
        self.require_may_run(stocktake.inventory)
        finish(stocktake, request.user)
        return self.answer(stocktake)

    @action(detail=True)
    def csv(self, request, pk):
        """The lines as a file for a spreadsheet, also while the stocktake is running."""
        stocktake = self.get_object()
        response = HttpResponse(result_csv(Overview(stocktake)), content_type="text/csv; charset=utf-8")
        name = f"stocktake-{day_of(stocktake.finished_at or stocktake.updated_at, stocktake.inventory).isoformat()}.csv"
        response["Content-Disposition"] = content_disposition_header(True, name)
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class EntryChecksView(StandardOrAPIKeyAuthMixin, InventoryAccessMixin, APIView):
    """When an entry was last checked, for the card on its page. Each part is null if there is nothing to say.

    checked is when it was found, or for a place, when a stocktake of all of it was finished. missing is there if the
    last stocktake didn't find it. running is one that a box or place belongs to. can_start says whether this person may
    start one.
    """

    api_key_scope = READ_WRITE
    required_action = "read"
    permission_classes = (IsAuthenticated,)
    http_method_names = ("get", "options")

    def get(self, request, entry_uuid):
        entry = get_object_or_404(
            InventoryEntry.objects.select_related("inventory"), pk=entry_uuid, inventory__in=self.get_accessible_inventories(),
        )
        checked = missing = running = None
        if entry.type in CHECKED_TYPES and (line := last_found(entry)):
            checked = {"at": line.found_at, "by": person(line.found_by), "how": line.found_how, **_name(line.stocktake)}
        if entry.type != "article":
            checks = PlaceChecks(entry.inventory_id, Tree(entry.inventory_id))
            # A box is ticked off itself in the stocktakes around it, only its own ones say more.
            of_place = checks.finished.get(entry.pk) if entry.type == "box" else checks.last(entry.pk)
            if of_place and (checked is None or checked["at"] < of_place.finished_at):
                checked = {"at": of_place.finished_at, "by": person(of_place.finished_by), "how": "", **_name(of_place)}
            running = checks.running_for(entry.pk)
        if entry.type in CHECKED_TYPES and (line := last_missing(entry, checked and checked["at"])):
            missing = {"at": line.stocktake.finished_at, "lost": line.outcome == Line.Outcome.LOST, **_name(line.stocktake)}
        return Response({
            "checked": checked, "missing": missing,
            "running": running and _name(running)["stocktake"], "can_start": may_run(request.user, entry.inventory),
        })


def _name(stocktake):
    return {"stocktake": {"uuid": str(stocktake.pk), "name": stocktake.name}}
