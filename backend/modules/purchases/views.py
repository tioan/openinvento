from datetime import date
from typing import ClassVar
from uuid import UUID

from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.http import content_disposition_header
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from account_auth.profile_images import ProfileImages
from account_auth.role_views import READ_EDIT, InventoryAccessMixin
from account_auth.roles import members_who_may, note_asked
from inventory.lifecycle import not_deleted
from inventory.models import Inventory, InventoryEntry
from openinvento.api_errors import ApiError, api_error, invalid_parameter

from .access import Level, can_name_owner, can_take_over, level_of, settings_of
from .changes import is_commercial, write_kind
from .disposals import change_disposal, dispose, undo_disposal, value_again
from .locks import locked
from .models import (
    COMMERCIAL_FIELDS,
    COMMERCIAL_LINE_FIELDS,
    Disposal,
    DisposalReason,
    InventoryKind,
    MemberAccess,
    Purchase,
    PurchaseAccess,
    PurchaseChange,
    PurchasedPiece,
    PurchaseLine,
    PurchaseReturn,
    PurchaseSettings,
    Receipt,
    ReplacementValue,
)
from .purchase_export import (
    exported_purchases,
    purchases_csv,
    purchases_zip,
    receipt_name,
)
from .recording import (
    add_line,
    add_receipt,
    cancel,
    change,
    change_warranty,
    delete_receipt,
    delete_return,
    free_pieces,
    link_pieces,
    mark_receipt,
    record,
    remove_line,
    return_pieces,
    undo,
    unlink_piece,
)
from .report import Kind, Options, build_report
from .report_csv import disposals_csv, report_csv
from .report_pdf import report_pdf
from .report_texts import Texts
from .serializers import (
    CancelSerializer,
    ChangedPurchaseSerializer,
    DisposalSerializer,
    ExportSerializer,
    GonePiecesSerializer,
    LinePiecesSerializer,
    MarkedReceiptSerializer,
    NewDisposalSerializer,
    NewLineSerializer,
    NewOwnerSerializer,
    NewPurchaseSerializer,
    PieceWarrantySerializer,
    ReceiptSerializer,
    ReplacementValueSerializer,
    ReportSerializer,
    ReturnSerializer,
    SettingsSerializer,
    SetUpSerializer,
    access_data,
    change_data,
    disposal_data,
    entry_data,
    pieces_in_stock,
    purchase_data,
    receipt_data,
)
from .values import Note, article_data, load_values, noted, totals_data

PAGE_SIZE = 50

_LEVEL_ERRORS = {
    Level.SEE: ApiError.PURCHASES_ACCESS_REQUIRED,
    Level.RECORD: ApiError.PURCHASES_RECORD_REQUIRED,
    Level.OWNER: ApiError.PURCHASES_OWNER_REQUIRED,
}


def flag(request, name):
    return request.query_params.get(name, "false").lower() in ("true", "1", "on")


class PurchasesView(InventoryAccessMixin, APIView):
    """Purchases are private, so API keys don't work here: these views only know the session."""

    required_action = READ_EDIT
    permission_classes = (IsAuthenticated,)

    def require(self, inventory, level):
        """The settings of the inventory if the user may do this there, otherwise an error."""
        settings = settings_of(inventory)
        own = level_of(self.request.user, settings)
        if own < level:
            # Whoever can't see purchases only learns that, whatever they tried.
            raise api_error(ApiError.PURCHASES_ACCESS_REQUIRED if own < Level.SEE else _LEVEL_ERRORS[level])
        return settings

    def require_for(self, purchase, level):
        """The same for one purchase or disposal. Whoever can't see it gets the 404 of a purchase that doesn't exist."""
        if level_of(self.request.user, settings_of(purchase.inventory)) < Level.SEE:
            raise Http404
        self.require_role(purchase)
        self.require(purchase.inventory, level)

    def get_purchase(self, purchase_uuid, level):
        purchase = get_object_or_404(Purchase.objects.select_related("inventory"), pk=purchase_uuid)
        self.require_for(purchase, level)
        return purchase

    def get_line(self, line_id, level):
        line = get_object_or_404(PurchaseLine.objects.select_related("purchase__inventory"), pk=line_id)
        self.require_for(line.purchase, level)
        return line

    def get_return(self, return_id, level):
        returned = get_object_or_404(
            PurchaseReturn.objects.select_related("line__purchase__inventory"), pk=return_id,
        )
        self.require_for(returned.line.purchase, level)
        return returned

    def get_piece(self, piece_id, level):
        purchased = get_object_or_404(
            PurchasedPiece.objects.select_related("line__purchase__inventory"), pk=piece_id,
        )
        self.require_for(purchased.line.purchase, level)
        return purchased

    def gone_pieces(self):
        """Which recorded pieces go when something is undone, in the body of the request."""
        serializer = GonePiecesSerializer(data=self.request.data)
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data["pieces"]

    @staticmethod
    def check_commercial(inventory_id, fields, lines):
        """Net amounts, tax rates and the like can only be saved where somebody can also see them."""
        sent = any(name in fields for name in COMMERCIAL_FIELDS)
        if (sent or any(name in line for line in lines for name in COMMERCIAL_LINE_FIELDS)) and not is_commercial(inventory_id):
            raise api_error(ApiError.PURCHASES_NOT_COMMERCIAL)

    def get_receipt(self, receipt_uuid, level):
        receipt = get_object_or_404(Receipt.objects.select_related("purchase__inventory"), pk=receipt_uuid)
        self.require_for(receipt.purchase, level)
        return receipt

    @staticmethod
    def loaded(purchases):
        return purchases.prefetch_related("lines__entry", "lines__purchase", "lines__returns", "lines__pieces__piece", "receipts")

    def purchase_response(self, purchase, status=200):
        data = purchase_data(self.loaded(Purchase.objects).get(pk=purchase.pk), is_commercial(purchase.inventory_id))
        # Only for a single purchase: the dialogs that take pieces out of the stock ask which ones, lists don't.
        ids = [line["entry"] for line in data["lines"] if line["entry"]]
        data["pieces_in_stock"] = pieces_in_stock(ids)
        free = {str(pk): pieces for pk, pieces in free_pieces(InventoryEntry.objects.filter(pk__in=ids)).items()}
        for line in data["lines"]:
            line["free"] = free.get(line["entry"])
        return Response(data, status=status)


class SettingsView(PurchasesView):
    """What the user may do here. POST sets purchases up, PATCH changes them for the owner."""

    required_action: ClassVar[dict[str, str]] = {"GET": "read", "POST": "admin", "PATCH": "edit"}

    def respond(self, inventory, status=200):
        return Response(access_data(self.request.user, inventory, settings_of(inventory), ProfileImages(self.request)), status=status)

    def get(self, request, inventory_uuid):
        return self.respond(self.get_inventory(request, inventory_uuid))

    def post(self, request, inventory_uuid):
        inventory = self.get_inventory(request, inventory_uuid)
        serializer = SetUpSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                PurchaseSettings.objects.create(inventory=inventory, owner=request.user, **serializer.validated_data)
        except IntegrityError:
            raise api_error(ApiError.PURCHASES_ALREADY_SET_UP) from None
        return self.respond(inventory, status=201)

    def patch(self, request, inventory_uuid):
        inventory = self.get_inventory(request, inventory_uuid)
        self.require(inventory, Level.OWNER)
        serializer = SettingsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        fields = serializer.validated_data
        with locked(inventory.pk):
            settings = self.require(inventory, Level.OWNER)
            for name in ("currency", "all_members"):
                if name in fields:
                    setattr(settings, name, fields[name])
            before = settings.kind
            settings.kind = fields.get("kind", before)
            settings.save()
            if settings.kind != before:
                write_kind(settings, request.user, before)
            self.set_access(settings, {row["user"]: row["access"] for row in fields.get("members", ())})
        return self.respond(inventory)

    @staticmethod
    def set_access(settings, chosen):
        members = members_who_may("read", settings.inventory_id).filter(uuid__in=chosen).exclude(pk=settings.owner_id)
        if len(members) != len(chosen):
            raise invalid_parameter("members")
        for member in members:
            access = chosen[member.uuid]
            if access == MemberAccess.NONE:
                PurchaseAccess.objects.filter(settings=settings, user=member).delete()
            else:
                PurchaseAccess.objects.update_or_create(
                    settings=settings, user=member, defaults={"can_record": access == MemberAccess.RECORD},
                )


class TransferView(SettingsView):
    """Make another member who may edit the owner. The old one may still record until the new one decides otherwise."""

    http_method_names = ("post", "options")
    required_action = "edit"

    def post(self, request, inventory_uuid):
        # An instance administrator doesn't have to be a member to help an inventory without an owner.
        inventory = get_object_or_404(Inventory, uuid=inventory_uuid)
        by_admin = can_name_owner(request.user, settings_of(inventory))
        if by_admin:
            # Being an instance administrator is what counts here, not a role.
            note_asked(self.needed_action())
        else:
            self.require(self.get_inventory(request, inventory_uuid), Level.OWNER)
        serializer = NewOwnerSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        editors = members_who_may("edit", inventory)
        member = editors.filter(uuid=serializer.validated_data["user"], is_active=True).first()
        if member is None:
            raise invalid_parameter("user")
        with locked(inventory.pk):
            settings = settings_of(inventory)
            if by_admin and not can_name_owner(request.user, settings):
                raise api_error(ApiError.PURCHASES_CANNOT_TAKE_OVER)
            if not by_admin:
                settings = self.require(inventory, Level.OWNER)
                if member != request.user:
                    PurchaseAccess.objects.update_or_create(
                        settings=settings, user=request.user, defaults={"can_record": True},
                    )
            settings.owner = member
            settings.save(update_fields=("owner",))
        return self.respond(inventory)


class TakeOverView(SettingsView):
    """A member who may record becomes the owner after the old one has left, or has lost the role for it."""

    http_method_names = ("post", "options")
    required_action = "edit"

    def post(self, request, inventory_uuid):
        inventory = self.get_inventory(request, inventory_uuid)
        with locked(inventory.pk):
            settings = self.require(inventory, Level.RECORD)
            if not can_take_over(request.user, settings):
                raise api_error(ApiError.PURCHASES_CANNOT_TAKE_OVER)
            settings.owner = request.user
            settings.save(update_fields=("owner",))
        return self.respond(inventory)


class PurchaseListView(PurchasesView):
    """The purchases of an inventory in pages, the latest first, with a search and filters. POST records one."""

    def get(self, request, inventory_uuid):
        inventory = self.get_inventory(request, inventory_uuid)
        commercial = self.require(inventory, Level.SEE).kind == InventoryKind.COMMERCIAL
        everything = Purchase.objects.filter(inventory=inventory)
        page = Paginator(self.filtered(everything, inventory, commercial), PAGE_SIZE).get_page(request.query_params.get("page"))
        page.object_list = self.loaded(page.object_list)
        dates = everything.filter(purchased_on__isnull=False)
        return Response({
            "count": page.paginator.count,
            "page": page.number,
            "pages": page.paginator.num_pages,
            "purchases": [purchase_data(purchase, commercial) for purchase in page.object_list],
            # For the filters and, while recording, as suggestions.
            "shops": sorted(everything.order_by().values_list("shop", flat=True).distinct(), key=str.casefold),
            "years": sorted({day.year for day in dates.order_by().dates("purchased_on", "year")}, reverse=True),
        })

    def filtered(self, purchases, inventory, commercial):
        parameters = self.request.query_params
        if year := parameters.get("year"):
            try:
                first = date(int(year), 1, 1)
            except (ValueError, OverflowError):
                raise invalid_parameter("year") from None
            purchases = purchases.filter(purchased_on__gte=first, purchased_on__lte=first.replace(month=12, day=31))
        if shop := parameters.get("shop"):
            purchases = purchases.filter(shop=shop)
        if query := parameters.get("search", "").strip():
            lines = PurchaseLine.objects.filter(
                # The name in another inventory is none of the members' business here.
                Q(entry_name__icontains=query) | Q(not_deleted("entry__"), entry__name__icontains=query, entry__inventory=inventory)
                # What was remembered: the same as on the piece, unless that is in another inventory now.
                | Q(pieces__serial_number__icontains=query),
            )
            # Where the invoice number isn't shown, nobody would know why the search finds the purchase.
            found_invoice = Q(invoice_number__icontains=query) if commercial else Q()
            purchases = purchases.filter(
                Q(shop__icontains=query) | Q(order_number__icontains=query) | Q(note__icontains=query) | found_invoice
                | Q(pk__in=lines.values("purchase")),
            )
        return purchases

    def post(self, request, inventory_uuid):
        inventory = self.get_inventory(request, inventory_uuid)
        settings = self.require(inventory, Level.RECORD)
        serializer = NewPurchaseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        fields = {"currency": settings.currency, **serializer.validated_data}
        lines = fields.pop("lines")
        self.check_commercial(inventory.pk, fields, lines)
        return self.purchase_response(record(inventory.pk, fields, lines, request), status=201)


class PurchaseView(PurchasesView):
    """One purchase. DELETE undoes it, with ?remove_stock=true together with the pieces it had added.

    A commercial purchase is cancelled instead (CancelView).
    """

    def get(self, request, purchase_uuid):
        return self.purchase_response(self.get_purchase(purchase_uuid, Level.SEE))

    def patch(self, request, purchase_uuid):
        purchase = self.get_purchase(purchase_uuid, Level.RECORD)
        serializer = ChangedPurchaseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        fields = dict(serializer.validated_data)
        lines = {line.pop("id"): line for line in map(dict, fields.pop("lines", ()))}
        self.check_commercial(purchase.inventory_id, fields, lines.values())
        return self.purchase_response(change(purchase, fields, lines, request.user))

    def delete(self, request, purchase_uuid):
        purchase = self.get_purchase(purchase_uuid, Level.RECORD)
        undo(purchase, request.user, flag(request, "remove_stock"), self.gone_pieces())
        return Response(status=204)


class CancelView(PurchasesView):
    """Cancel a commercial purchase, for good and with a reason. It stays visible, but counts nowhere."""

    def post(self, request, purchase_uuid):
        purchase = self.get_purchase(purchase_uuid, Level.RECORD)
        serializer = CancelSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        fields = serializer.validated_data
        return self.purchase_response(
            cancel(purchase, request.user, fields["reason"], fields["remove_stock"], fields["pieces"]),
        )


class ChangeListView(PurchasesView):
    """What was changed in a commercial inventory, the latest first, in pages. ?purchase= shows those of one purchase."""

    http_method_names = ("get", "options")

    def get(self, request, inventory_uuid):
        inventory = self.get_inventory(request, inventory_uuid)
        self.require(inventory, Level.SEE)
        changes = PurchaseChange.objects.filter(inventory=inventory)
        if purchase := request.query_params.get("purchase"):
            try:
                changes = changes.filter(purchase=UUID(purchase))
            except ValueError:
                raise invalid_parameter("purchase") from None
        page = Paginator(changes, PAGE_SIZE).get_page(request.query_params.get("page"))
        return Response({
            "count": page.paginator.count,
            "page": page.number,
            "pages": page.paginator.num_pages,
            "changes": [change_data(change) for change in page.object_list],
        })


class LineListView(PurchasesView):
    """Add a line to a saved purchase."""

    def post(self, request, purchase_uuid):
        purchase = self.get_purchase(purchase_uuid, Level.RECORD)
        serializer = NewLineSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.check_commercial(purchase.inventory_id, {}, [serializer.validated_data])
        return self.purchase_response(add_line(purchase, serializer.validated_data, request), status=201)


class LineView(PurchasesView):
    """Remove a line, with ?remove_stock=true together with the pieces it had added."""

    def delete(self, request, line_id):
        line = self.get_line(line_id, Level.RECORD)
        return self.purchase_response(remove_line(line, request.user, flag(request, "remove_stock"), self.gone_pieces()))


class LinePieceListView(PurchasesView):
    """Say later which pieces were bought with a line."""

    def post(self, request, line_id):
        line = self.get_line(line_id, Level.RECORD)
        serializer = LinePiecesSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return self.purchase_response(link_pieces(line, request.user, **serializer.validated_data), status=201)


class LinePieceView(PurchasesView):
    """Change the warranty of one piece, or say that it doesn't belong to the line. The piece itself stays."""

    def patch(self, request, piece_id):
        purchased = self.get_piece(piece_id, Level.RECORD)
        serializer = PieceWarrantySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return self.purchase_response(change_warranty(purchased, request.user, **serializer.validated_data))

    def delete(self, request, piece_id):
        return self.purchase_response(unlink_piece(self.get_piece(piece_id, Level.RECORD), request.user))


class ReturnListView(PurchasesView):
    """Pieces of a line go back to the shop, all or some of them."""

    def post(self, request, line_id):
        line = self.get_line(line_id, Level.RECORD)
        serializer = ReturnSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        fields = dict(serializer.validated_data)
        remove_stock, pieces = fields.pop("remove_stock"), list(dict.fromkeys(fields.pop("pieces")))
        return self.purchase_response(return_pieces(line, request.user, fields, remove_stock, pieces), status=201)


class ReturnView(PurchasesView):
    """Delete a return that was a mistake. The pieces it had taken out are back in the stock."""

    def delete(self, request, return_id):
        return self.purchase_response(delete_return(self.get_return(return_id, Level.RECORD), request.user))


class ReceiptListView(PurchasesView):
    """Add a receipt: an uploaded file or a link."""

    parser_classes = (MultiPartParser, FormParser, JSONParser)

    def post(self, request, purchase_uuid):
        purchase = self.get_purchase(purchase_uuid, Level.RECORD)
        serializer = ReceiptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(receipt_data(add_receipt(purchase, request.user, serializer)), status=201)


class ReceiptView(PurchasesView):
    """Download the file of a receipt, or delete the receipt. In a commercial inventory, PATCH marks it as replaced."""

    def get(self, request, receipt_uuid):
        receipt = self.get_receipt(receipt_uuid, Level.SEE)
        if not receipt.file or not receipt.file.storage.exists(receipt.file.name):
            raise Http404
        response = FileResponse(receipt.file.open("rb"), as_attachment=True, filename=receipt_name(receipt, receipt.purchase))
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    def delete(self, request, receipt_uuid):
        delete_receipt(self.get_receipt(receipt_uuid, Level.RECORD), request.user)
        return Response(status=204)

    def patch(self, request, receipt_uuid):
        receipt = self.get_receipt(receipt_uuid, Level.RECORD)
        serializer = MarkedReceiptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(receipt_data(mark_receipt(receipt, request.user, **serializer.validated_data)))


class EntryView(PurchasesView):
    """The purchases of one article, for its card. Without access it only says so, the same for every article."""

    def get(self, request, entry_uuid):
        entry = get_object_or_404(
            InventoryEntry.with_archived.select_related("inventory"),
            uuid=entry_uuid, type="article", inventory__in=self.get_accessible_inventories(),
        )
        data = access_data(request.user, entry.inventory, settings_of(entry.inventory))
        if data["can_see"]:
            purchases = Purchase.objects.filter(inventory=entry.inventory, cancelled_at=None, lines__entry=entry).distinct()
            data.update(entry_data(entry, list(self.loaded(purchases))))
        return Response(data)


class DisposalListView(PurchasesView):
    """What was given away, broke, got lost or was stolen, the latest first, in pages."""

    def get(self, request, inventory_uuid):
        inventory = self.get_inventory(request, inventory_uuid)
        self.require(inventory, Level.SEE)
        disposals = Disposal.objects.filter(inventory=inventory)
        if reason := request.query_params.get("reason"):
            if reason not in DisposalReason.values:
                raise invalid_parameter("reason")
            disposals = disposals.filter(reason=reason)
        disposals = disposals.select_related("entry").prefetch_related("pieces")
        page = Paginator(disposals, PAGE_SIZE).get_page(request.query_params.get("page"))
        return Response({
            "count": page.paginator.count,
            "page": page.number,
            "pages": page.paginator.num_pages,
            "disposals": [disposal_data(disposal) for disposal in page.object_list],
        })

    def post(self, request, inventory_uuid):
        inventory = self.get_inventory(request, inventory_uuid)
        settings = self.require(inventory, Level.RECORD)
        serializer = NewDisposalSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        fields = {"received_currency": settings.currency, **serializer.validated_data}
        entry, remove_stock, pieces = (fields.pop(name) for name in ("entry", "remove_stock", "pieces"))
        disposal = dispose(settings, entry, fields, remove_stock, pieces, request.user)
        return Response(disposal_data(disposal), status=201)


class DisposalView(PurchasesView):
    """Change or undo one disposal. Undoing puts its pieces back into the stock."""

    http_method_names = ("patch", "delete", "options")

    def get_disposal(self, disposal_id):
        disposal = get_object_or_404(Disposal.objects.select_related("inventory"), pk=disposal_id)
        self.require_for(disposal, Level.RECORD)
        return disposal

    def patch(self, request, disposal_id):
        disposal = self.get_disposal(disposal_id)
        serializer = DisposalSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        return Response(disposal_data(change_disposal(disposal, serializer.validated_data)))

    def delete(self, request, disposal_id):
        undo_disposal(self.get_disposal(disposal_id))
        return Response(status=204)


class DisposalValueView(DisposalView):
    """Calculate the value of a disposal again with the purchases as they are now."""

    http_method_names = ("post", "options")

    def post(self, request, disposal_id):
        disposal = self.get_disposal(disposal_id)
        return Response(disposal_data(value_again(disposal, settings_of(disposal.inventory).currency)))


class InventoryValueView(PurchasesView):
    """What everything in an inventory is worth, with its areas. Together they are the total."""

    def get(self, request, inventory_uuid):
        inventory = self.get_inventory(request, inventory_uuid)
        values = load_values(self.require(inventory, Level.SEE))
        return Response({
            "total": totals_data(values.total()),
            "areas": [
                {"uuid": str(area.pk), "name": area.name, **totals_data(values.total(area.pk))}
                for area in values.areas()
            ],
            # Articles that are in no area.
            "elsewhere": totals_data(values.total_outside_areas()),
        })


class ValuedArticlesView(PurchasesView):
    """The articles that a total has a note about, in pages. With ?entry= only those in or below that entry."""

    def get(self, request, inventory_uuid):
        inventory = self.get_inventory(request, inventory_uuid)
        settings = self.require(inventory, Level.SEE)
        try:
            note = Note(request.query_params.get("note", ""))
        except ValueError:
            raise invalid_parameter("note") from None
        entry = None
        if entry_uuid := request.query_params.get("entry"):
            try:
                entry = InventoryEntry.with_archived.filter(uuid=entry_uuid, inventory=inventory).first()
            except ValidationError:
                raise invalid_parameter("entry") from None
            if entry is None:
                raise Http404
        values = load_values(settings)
        found = noted(values, note, None if entry is None else entry.pk)
        page = Paginator(found, PAGE_SIZE).get_page(request.query_params.get("page"))
        return Response({
            "count": page.paginator.count,
            "page": page.number,
            "pages": page.paginator.num_pages,
            "entry_name": entry.name if entry else None,
            "articles": [
                {
                    "uuid": str(value.entry.pk),
                    "name": value.entry.name,
                    "quantity": value.entry.quantity,
                    "place": values.place(value.entry),
                }
                for value in page.object_list
            ],
        })


class ReportView(PurchasesView):
    """The insurance report as a file, see report.py. It is made for every request and not stored."""

    def get(self, request, inventory_uuid):
        inventory = self.get_inventory(request, inventory_uuid)
        settings = self.require(inventory, Level.SEE)
        serializer = ReportSerializer(data=request.query_params, context={"inventory": inventory})
        serializer.is_valid(raise_exception=True)
        chosen = serializer.validated_data
        texts = Texts(chosen["language"])
        options = Options(
            Kind(chosen["value"]), chosen["area"], chosen["lowest"], chosen["period"], chosen["notes"], chosen["recipients"],
        )
        report = build_report(settings, options, timezone.localdate())
        name = f"{texts('file_name')}-{report.day.isoformat()}"
        if chosen["file"] == "pdf":
            content, content_type, name = report_pdf(report, texts, chosen["photos"]), "application/pdf", f"{name}.pdf"
        elif chosen["file"] == "csv":
            content, content_type, name = report_csv(report, texts), "text/csv; charset=utf-8", f"{name}.csv"
        else:
            first, last = (day.isoformat() for day in chosen["period"])
            name = f"{texts('disposals_file')}-{first}-{last}.csv"
            content, content_type = disposals_csv(report, texts), "text/csv; charset=utf-8"
        response = HttpResponse(content, content_type=content_type)
        response["Content-Disposition"] = content_disposition_header(True, name)
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class ExportView(PurchasesView):
    """The purchases as a CSV file, or as a ZIP file with the receipts."""

    http_method_names = ("get", "options")

    def get(self, request, inventory_uuid):
        inventory = self.get_inventory(request, inventory_uuid)
        commercial = self.require(inventory, Level.SEE).kind == InventoryKind.COMMERCIAL
        serializer = ExportSerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        fields = serializer.validated_data
        purchases = exported_purchases(inventory, fields["period"], fields["cancelled"])
        name = f"purchases-{timezone.localdate().isoformat()}"
        if fields["file"] == "zip":
            content = purchases_zip(purchases, commercial, fields["cancelled"])
            response = FileResponse(content, as_attachment=True, filename=f"{name}.zip", content_type="application/zip")
        else:
            content = purchases_csv(purchases, commercial, fields["cancelled"])
            response = HttpResponse(content, content_type="text/csv; charset=utf-8")
            response["Content-Disposition"] = content_disposition_header(True, f"{name}.csv")
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class EntryValueView(PurchasesView):
    """What an article or everything in a box, shelf or area is worth. Without access it only says so."""

    def get_entry(self, entry_uuid, **filters):
        return get_object_or_404(
            InventoryEntry.with_archived.select_related("inventory"),
            uuid=entry_uuid, inventory__in=self.get_accessible_inventories(), **filters,
        )

    def respond(self, entry):
        settings = settings_of(entry.inventory)
        data = access_data(self.request.user, entry.inventory, settings)
        if data["can_see"]:
            values = load_values(settings, entry)
            data["total"] = totals_data(values.total(entry.pk))
            if entry.type == "article":
                data["article"] = article_data(values.articles[entry.pk])
                data["has_contents"] = values.has_contents(entry.pk)
        return Response(data)

    def get(self, request, entry_uuid):
        return self.respond(self.get_entry(entry_uuid))


class ReplacementValueView(EntryValueView):
    """Enter what one piece of an article would cost today, or remove that again."""

    http_method_names = ("put", "delete", "options")

    def get_article(self, entry_uuid):
        entry = self.require_role(self.get_entry(entry_uuid, type="article"))
        return entry, self.require(entry.inventory, Level.RECORD)

    def put(self, request, entry_uuid):
        entry, settings = self.get_article(entry_uuid)
        serializer = ReplacementValueSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ReplacementValue.objects.update_or_create(
            inventory=entry.inventory, entry=entry,
            defaults={"currency": settings.currency, **serializer.validated_data},
        )
        return self.respond(entry)

    def delete(self, request, entry_uuid):
        entry, _ = self.get_article(entry_uuid)
        ReplacementValue.objects.filter(inventory=entry.inventory, entry=entry).delete()
        return self.respond(entry)
