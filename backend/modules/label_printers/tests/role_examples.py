"""One request for every route of this module, see account_auth/tests/tests_role_routes.py."""

from uuid import uuid4

from account_auth.tests.tests_role_routes import Case

from ..jobs import create_job
from ..models import LabelPrinter, PrintJob

WITHOUT_ROLE = {"PrinterAdministrationViewSet": "instance administrators"}


def set_up(world):
    pass


def cases(world, user):
    # One for each user, because a printer takes only so many waiting jobs.
    printer = LabelPrinter.objects.create(name="Tape", host="127.0.0.1")
    printer.assignments.create(inventory=world.inventory)
    # A stranger can't have a job there, so theirs is one of a member.
    owner = user if user.inventories.filter(pk=world.inventory.pk).exists() else world.member
    label = {"entry": str(world.article.pk), "value": "A1", "identifier": "A1", "name": "Drill", "label_code": ""}

    def job(state):
        new = create_job(printer, owner, [label], "code", uuid=uuid4(), inventory=world.inventory)
        PrintJob.objects.filter(pk=new.pk).update(state=state)
        return f"/api/label-printers/jobs/{new.pk}/"

    order = {
        "uuid": str(uuid4()), "printer": str(printer.pk), "inventory": str(world.inventory.pk), "uuids": [str(world.article.pk)],
    }
    about = f"?inventory={world.inventory.pk}"
    return {
        "PrintersView.GET": Case("read", "get", f"/api/label-printers/printers/{about}"),
        "PrintJobViewSet.list": Case("read", "get", f"/api/label-printers/jobs/{about}"),
        "PrintJobViewSet.retrieve": Case("read", "get", job(PrintJob.State.SENT)),
        "PrintJobViewSet.create": Case("edit", "post", "/api/label-printers/jobs/", order),
        "PrintJobViewSet.cancel": Case("edit", "post", f"{job(PrintJob.State.QUEUED)}cancel/"),
        "PrintJobViewSet.again": Case("edit", "post", f"{job(PrintJob.State.FAILED)}again/", {"uuid": str(uuid4())}),
    }
