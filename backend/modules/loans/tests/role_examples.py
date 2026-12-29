"""One request for every route of this module, see account_auth/tests/tests_role_routes.py."""

from datetime import timedelta

from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from account_auth.tests.tests_role_routes import Case, png
from inventory.models import InventoryEntry

from ..availability import today
from ..models import (
    Checklist,
    Kit,
    KitLoan,
    Loan,
    LoanCheck,
    LoanPhoto,
    Reservation,
    ReservationRequest,
)

WITHOUT_ROLE = {
    "ICalFeedView": "no account, the link belongs to a member",
}


def set_up(world):
    create = InventoryEntry.objects.create
    world.requested = {}
    world.loans, world.reservations, world.kit_loans, world.loan_photos, world.requests = {}, {}, {}, {}, {}
    world.camera = create(inventory=world.inventory, type="article", name="Camera", quantity=50)
    world.kit = Kit.objects.create(inventory=world.inventory, name="Film set")
    world.kit.items.create(entry=world.camera, quantity=1)
    world.checklist = Checklist.objects.create(kind="lend", inventory=world.inventory)
    # None is somebody who left.
    for user in (*world.users.values(), world.member, None):
        key = user and user.pk
        world.loans[key] = Loan.objects.create(entry=world.camera, lent_by=user)
        world.reservations[key] = Reservation.objects.create(
            entry=world.camera, reserved_by=user, starts_on=today(), ends_on=today() + timedelta(days=1),
        )
        world.kit_loans[key] = KitLoan.objects.create(kit=world.kit, name="Film set")
        Loan.objects.create(entry=world.camera, lent_by=user, kit_loan=world.kit_loans[key])
        returned = Loan.objects.create(entry=world.camera, lent_by=user, returned_at=timezone.now())
        world.loan_photos[key] = LoanPhoto.objects.create(loan=returned, image=ContentFile(png(), name="photo.png"))
        if user:
            world.requests[key] = ReservationRequest.objects.create(
                inventory=world.inventory, requested_by=user, starts_on=today(), ends_on=today(),
            )
            world.requests[key].items.create(entry=world.camera, name="Camera")
            accepted = ReservationRequest.objects.create(
                inventory=world.inventory, requested_by=user, starts_on=today(), ends_on=today(), status="accepted",
            )
            world.requested[key] = Reservation.objects.create(
                entry=world.camera, reserved_by=user, starts_on=today(), ends_on=today(),
                request_item=accepted.items.create(entry=world.camera, name="Camera", accepted=True),
            )
    world.problem = LoanCheck.objects.create(
        loan=world.loan_photos[None].loan, kind="return", state="problem", text="Lens", required=False, position=0,
    )


def cases(world, user):
    # Somebody who is no member asks for what belongs to a member.
    own = user.pk if user.pk in world.loans else world.member.pk
    loan, left = world.loans[own].pk, world.loans[None].pk
    photo = world.loan_photos[own]
    # Of another member. For the own ones no role is needed, see LoanAccess.
    others = world.member.pk
    inventory, camera = str(world.inventory.pk), str(world.camera.pk)
    reservation, left_reservation = world.reservations[own].pk, world.reservations[None].pk
    requested = world.requested[own].pk
    days = {"starts_on": str(today()), "ends_on": str(today())}
    items = {"items": [{"entry": camera}]}
    kit = {"inventory": inventory, "name": "Set", "items": [{"entry": camera, "quantity": 1}]}
    checklist = {"kind": "return", "inventory": inventory, "items": [{"text": "Clean"}]}
    problem = {"items": [{"text": "Charged"}]}
    image = lambda: {"image": SimpleUploadedFile("photo.png", png(), content_type="image/png")}
    settings, feed = f"/api/loans/settings/{inventory}/", f"/api/loans/feed/{inventory}/"
    requests = "/api/loans/requests/"
    reservations, kits, checklists = "/api/loans/reservations/", "/api/loans/kits/", "/api/loans/checklists/"
    return {
        "LoanViewSet.list": Case("read", "get", "/api/loans/", for_everybody=True),
        "LoanViewSet.retrieve": Case("read", "get", f"/api/loans/{loan}/"),
        "LoanViewSet.create": Case("borrow", "post", "/api/loans/", {"entry": camera}),
        "LoanViewSet.update": Case("borrow", "put", f"/api/loans/{loan}/", {"entry": camera, "notes": "Trip"}),
        "LoanViewSet.partial_update": Case("borrow", "patch", f"/api/loans/{loan}/", {"notes": "Trip"}),
        "LoanViewSet.destroy": Case("edit", "delete", f"/api/loans/{loan}/"),
        "LoanViewSet.lend": Case("borrow", "post", "/api/loans/lend/", items),
        "LoanViewSet.return_loan": Case("read", "post", f"/api/loans/{loan}/return/"),
        "LoanViewSet.return_loan of somebody who left": Case("edit", "post", f"/api/loans/{left}/return/"),
        "LoanViewSet.return_loan of another member": Case("edit", "post", f"/api/loans/{world.loans[others].pk}/return/"),
        "LoanViewSet.return_several of another member": Case(
            "edit", "post", "/api/loans/return/", {"loans": [loan, world.loans[others].pk]},
        ),
        "LoanViewSet.return_several": Case("read", "post", "/api/loans/return/", {"loans": [loan]}),
        "LoanViewSet.photos": Case("read", "post", f"/api/loans/{photo.loan_id}/photos/", image(), "multipart"),
        "LoanViewSet.photos of somebody who left": Case(
            "edit", "post", f"/api/loans/{world.loan_photos[None].loan_id}/photos/", image(), "multipart",
        ),
        "ReservationViewSet.list": Case("read", "get", reservations, for_everybody=True),
        "ReservationViewSet.create": Case("borrow", "post", reservations, {"entry": camera, **days}),
        "ReservationViewSet.reserve": Case("borrow", "post", f"{reservations}reserve/", {**items, **days}),
        "ReservationViewSet.cancel": Case("read", "post", f"{reservations}{reservation}/cancel/"),
        "ReservationViewSet.cancel of somebody who left": Case("edit", "post", f"{reservations}{left_reservation}/cancel/"),
        "ReservationViewSet.cancel of another member": Case(
            "edit", "post", f"{reservations}{world.reservations[others].pk}/cancel/",
        ),
        "ReservationViewSet.lend of another member": Case(
            "edit", "post", f"{reservations}{world.reservations[others].pk}/lend/", status=403,
        ),
        "ReservationViewSet.cancel_several": Case("read", "post", f"{reservations}cancel/", {"reservations": [reservation]}),
        "ReservationViewSet.lend": Case("read", "post", f"{reservations}{requested}/lend/"),
        "ReservationViewSet.lend without a request": Case("borrow", "post", f"{reservations}{reservation}/lend/"),
        "ReservationViewSet.lend for another member": Case(
            "edit", "post", f"{reservations}{world.requested[others].pk}/lend/",
        ),
        "ReservationViewSet.lend of somebody who left": Case("edit", "post", f"{reservations}{left_reservation}/lend/"),
        "ReservationViewSet.lend_several": Case("read", "post", f"{reservations}lend/", {"reservations": [requested]}),
        "ReservationViewSet.lend_several without a request": Case(
            "borrow", "post", f"{reservations}lend/", {"reservations": [requested, reservation]},
        ),
        "ReservationRequestViewSet.list": Case("read", "get", requests, for_everybody=True),
        "ReservationRequestViewSet.create": Case("read", "post", requests, {"inventory": inventory, **items, **days}),
        "ReservationRequestViewSet.destroy": Case("read", "delete", f"{requests}{world.requests[own].pk}/"),
        "ReservationRequestViewSet.accept": Case("edit", "post", f"{requests}{world.requests[own].pk}/accept/"),
        "ReservationRequestViewSet.decline": Case("edit", "post", f"{requests}{world.requests[own].pk}/decline/"),
        "EntryLoansView.GET": Case("read", "get", f"/api/loans/entries/{camera}/"),
        "LoanSettingsView.GET": Case("read", "get", settings),
        "LoanSettingsView.PATCH": Case("admin", "patch", settings, {"show_names": True}),
        "KitViewSet.list": Case("read", "get", kits, for_everybody=True),
        "KitViewSet.retrieve": Case("read", "get", f"{kits}{world.kit.pk}/"),
        "KitViewSet.create": Case("edit", "post", kits, kit),
        "KitViewSet.update": Case("edit", "put", f"{kits}{world.kit.pk}/", kit),
        "KitViewSet.partial_update": Case("edit", "patch", f"{kits}{world.kit.pk}/", {"name": "Set"}),
        "KitViewSet.partial_update with a note for visitors": Case(
            "edit", "patch", f"{kits}{world.kit.pk}/", {"public_note": "Deposit"}, also="publish",
        ),
        "EntryLendingNoteView.PUT": Case("edit", "put", f"/api/loans/entries/{camera}/notes/", {"internal_note": "Fragile"}),
        "EntryLendingNoteView.PUT for visitors": Case(
            "edit", "put", f"/api/loans/entries/{camera}/notes/", {"public_note": "Deposit"}, also="publish",
        ),
        "InventoryLendingNotesView.GET": Case("read", "get", f"/api/loans/notes/{inventory}/"),
        "KitViewSet.destroy": Case("edit", "delete", f"{kits}{world.kit.pk}/"),
        "KitViewSet.lend": Case("borrow", "post", f"{kits}{world.kit.pk}/lend/"),
        "ReturnKitView.POST": Case("read", "post", f"/api/loans/kit-loans/{world.kit_loans[own].pk}/return/"),
        "ReturnKitView.POST of another member": Case(
            "edit", "post", f"/api/loans/kit-loans/{world.kit_loans[others].pk}/return/",
        ),
        "LoanPhotoView.GET": Case("read", "get", f"/api/loans/photos/{photo.pk}/"),
        "LoanPhotoView.DELETE": Case("read", "delete", f"/api/loans/photos/{photo.pk}/"),
        "LoanPhotoView.DELETE of somebody who left": Case(
            "edit", "delete", f"/api/loans/photos/{world.loan_photos[None].pk}/",
        ),
        "ChecklistViewSet.list": Case("read", "get", checklists, for_everybody=True),
        "ChecklistViewSet.retrieve": Case("read", "get", f"{checklists}{world.checklist.pk}/"),
        "ChecklistViewSet.create": Case("admin", "post", checklists, checklist),
        "ChecklistViewSet.create for an entry": Case(
            "admin", "post", checklists, {"kind": "return", "entry": camera, "items": [{"text": "Clean"}]},
        ),
        "ChecklistViewSet.create for a category": Case("admin", "post", checklists, {
            "kind": "return", "category": str(world.category.pk), "items": [{"text": "Clean"}],
        }),
        "ChecklistViewSet.update": Case(
            "admin", "put", f"{checklists}{world.checklist.pk}/", {**checklist, "kind": "lend"},
        ),
        "ChecklistViewSet.partial_update": Case("admin", "patch", f"{checklists}{world.checklist.pk}/", problem),
        "ChecklistViewSet.destroy": Case("admin", "delete", f"{checklists}{world.checklist.pk}/"),
        "ApplicableChecklistView.GET": Case("read", "get", f"{checklists}applicable/?kind=lend&entry={camera}"),
        "ApplicableChecklistView.GET of another member": Case(
            "edit", "get", f"{checklists}applicable/?kind=return&loan={world.loans[others].pk}",
        ),
        "ProblemViewSet.list": Case("read", "get", "/api/loans/problems/", for_everybody=True),
        "ProblemViewSet.resolve": Case("edit", "post", f"/api/loans/problems/{world.problem.pk}/resolve/"),
        "CalendarView.GET": Case("read", "get", f"/api/loans/calendar/{inventory}/?from={today()}&to={today()}"),
        "CalendarFeedView.GET": Case("read", "get", feed),
        "CalendarFeedView.POST": Case("read", "post", feed),
        "CalendarFeedView.DELETE": Case("read", "delete", feed),
    }
