"""One request for every route of this module, see account_auth/tests/tests_role_routes.py. Fork only."""

from account_auth.tests.tests_role_routes import Case

from ..models import LabelPrinter

WITHOUT_ROLE = {
    "ManagePrintersView": "instance administrators",
    "ManagePrinterView": "instance administrators",
    "TestLabelView": "instance administrators",
}
BASE = "/api/server-label-printers"


def set_up(world):
    # Saved without the check of the form. The server refuses its own address before it connects,
    # so the example sends nothing and still gets an answer.
    world.server_label_printer = LabelPrinter(inventory=world.inventory, name="Webhook", media="tze-12-360")
    world.server_label_printer.url = "http://127.0.0.1:9/labels"
    world.server_label_printer.save()


def cases(world, user):
    labels = {"uuids": [str(world.article.pk)]}
    return {
        "PrintersView.GET": Case("read", "get", f"{BASE}/printers/?inventory={world.inventory.pk}"),
        "PrintView.POST": Case("edit", "post", f"{BASE}/printers/{world.server_label_printer.pk}/print/", labels),
    }
