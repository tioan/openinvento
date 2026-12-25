"""Who may do what, and what the page gets to see."""

from unittest.mock import patch
from uuid import uuid4

from django.test import override_settings
from rest_framework.test import APIClient

from account_auth.models import CustomUser, InstanceSettings, InventoryRole
from account_auth.roles import change_role
from inventory.models import Label
from test_support import meanwhile

from ..addresses import PRIVATE_NETWORKS
from ..models import LabelPrinter, PrintJob
from .base import THIS_COMPUTER, PrinterTestCase


class JobTests(PrinterTestCase):
    def test_the_printers_of_an_inventory_without_their_addresses(self):
        LabelPrinter.objects.create(name="Not assigned", host="10.1.2.3")
        off = LabelPrinter.objects.create(name="Off", host="10.1.2.4", enabled=False)
        off.assignments.create(inventory=self.inventory)
        self.assertEqual(self.call("get", f"printers/?inventory={self.inventory.pk}"), {
            "running": None,
            "printers": [{
                "uuid": str(self.printer.pk), "name": "Tape", "media": "tze-36-360", "width_mm": 36, "last_error": "",
            }],
        })
        self.call("get", f"printers/?inventory={self.inventory.pk}", user=self.stranger, status=404)
        self.call("get", "printers/", status=400)

    def test_a_job_and_what_an_admin_of_the_inventory_sees(self):
        job = self.new_job(self.saw, self.drill, name=True, copies=2)
        code = Label.objects.get(entry=self.saw).code
        self.assertEqual([label["value"] for label in job.labels[:2]], [f"HTTPS://INVENTORY.EXAMPLE/I/{code}"] * 2)
        data = self.call("get", f"jobs/{job.pk}/", user=self.ben)
        self.assertEqual([label["name"] for label in data["labels"]], ["Säge Q", "Säge Q", "Drill", "Drill"])
        self.assertEqual((data["state"], data["count"], data["first"], data["error"]), ("queued", 4, "Säge Q", None))
        self.assertEqual((data["created_by"]["name"], data["created_by"]["image"]), ("anna", None))
        CustomUser.objects.filter(pk=self.anna.pk).update(image="anna.jpg")
        self.assertIn("anna.jpg", self.call("get", f"jobs/{job.pk}/", user=self.ben)["created_by"]["image"])
        self.assertEqual([row["uuid"] for row in self.call("get", f"jobs/?inventory={self.inventory.pk}")], [str(job.pk)])
        self.assertNotIn("127.0.0.1", str(data))
        self.call("get", f"jobs/{job.pk}/", user=self.stranger, status=404)
        self.call("get", f"jobs/?inventory={self.inventory.pk}", user=self.stranger, status=404)

    def test_the_role_decides_who_prints_and_whose_jobs_are_shown(self):
        change_role(self.inventory, self.ben, InventoryRole.EDITOR)
        of_anna, of_ben = self.new_job(), self.new_job(self.saw, user=self.ben)
        listed = f"jobs/?inventory={self.inventory.pk}"
        self.assertEqual({job["uuid"] for job in self.call("get", listed)}, {str(of_anna.pk), str(of_ben.pk)})
        self.assertEqual([job["uuid"] for job in self.call("get", listed, user=self.ben)], [str(of_ben.pk)])
        self.call("get", f"jobs/{of_anna.pk}/", user=self.ben, status=404)
        self.call("post", f"jobs/{of_anna.pk}/cancel/", user=self.ben, status=404)

        change_role(self.inventory, self.ben, InventoryRole.BORROWER)
        for path, order in (
            ("jobs/", self.order()), (f"jobs/{of_ben.pk}/cancel/", None), (f"jobs/{of_ben.pk}/again/", {"uuid": str(uuid4())}),
        ):
            self.assertEqual(self.call("post", path, order, user=self.ben, status=403)["code"], "role_insufficient")
        self.assertEqual(self.call("post", f"jobs/{of_ben.pk}/cancel/")["state"], "cancelled")

    def test_a_request_that_is_sent_again_prints_nothing_more(self):
        order = self.order(self.drill)
        first = self.call("post", "jobs/", order, status=201)
        self.assertEqual(self.call("post", "jobs/", order)["uuid"], first["uuid"])
        self.work()
        self.assertEqual(self.call("post", "jobs/", order)["state"], "sent")
        self.work()
        self.assertEqual(len(self.printed), 1)
        # Nobody else gets to know it.
        self.call("post", "jobs/", order, user=self.ben, status=400)

    def test_two_of_these_requests_at_the_same_moment(self):
        order = self.order(self.drill)
        self.call("post", "jobs/", order, status=201)
        with patch("modules.label_printers.views.find_repeated", return_value=None):
            self.assertEqual(self.call("post", "jobs/", order, status=201)["uuid"], order["uuid"])
        self.assertEqual(PrintJob.objects.count(), 1)

    def test_only_printers_and_entries_of_the_inventory(self):
        foreign = self.entry("Foreign", self.elsewhere)
        for change, code in (
            ({"inventory": str(self.elsewhere.pk)}, "inventory_not_accessible"),
            ({"uuids": [str(foreign.pk)]}, "inaccessible_items"),
            ({"uuids": [str(self.drill.pk), str(uuid4())]}, "inaccessible_items"),
            ({"printer": str(LabelPrinter.objects.create(name="Other", host="10.0.0.9").pk)}, "invalid_parameter"),
            ({"uuids": []}, "invalid_parameter"), ({"copies": 6}, "validation_error"), ({"layout": "narrow"}, "invalid_parameter"),
            ({"uuids": [str(self.drill.pk)] * 101, "copies": 2}, "invalid_parameter"),
            ({"uuids": [str(self.drill.pk)] * 201}, "invalid_parameter"),
        ):
            with self.subTest(code=code, change=str(change)[:60]):
                self.assertEqual(self.call("post", "jobs/", self.order(**change), status=400)["code"], code)
        for uuids in (["nonsense"], [None], [[]]):
            self.call("post", "jobs/", self.order(uuids=uuids), status=400)
        self.assertFalse(PrintJob.objects.exists())
        self.assertFalse(Label.objects.exists())

    def test_a_member_of_two_inventories_cant_mix_them(self):
        self.anna.inventories.add(self.elsewhere)
        order = self.order(self.drill, inventory=str(self.elsewhere.pk))
        self.assertEqual(self.call("post", "jobs/", order, status=400)["code"], "invalid_parameter")

    def test_a_name_that_cant_be_printed(self):
        self.drill.name = "鋸"
        self.drill.save()
        answer = self.call("post", "jobs/", self.order(name=True), status=400)
        self.assertEqual((answer["code"], answer["params"]), ("label_name_unprintable", {"characters": "鋸"}))
        self.assertFalse(PrintJob.objects.exists() or Label.objects.exists())

    def test_the_label_size_is_that_of_the_printer(self):
        LabelPrinter.objects.update(media="tze-12-360")
        job = self.new_job(media="tze-36-360")
        self.assertEqual((job.media, job.layout), ("tze-12-360", "narrow"))

    def test_cancelling_only_while_it_waits(self):
        job = self.new_job()
        self.assertEqual(self.call("post", f"jobs/{job.pk}/cancel/")["state"], "cancelled")
        self.assertEqual(self.work(job), ("cancelled", ""))
        self.assertEqual(self.printed, [])
        self.assertEqual(self.call("post", f"jobs/{job.pk}/cancel/", status=409)["code"], "print_job_not_waiting")
        PrintJob.objects.update(state="sending")
        self.call("post", f"jobs/{job.pk}/cancel/", status=409)

    def test_the_labels_that_are_missing_are_printed_again(self):
        self.fake.state.hangs_up_after = 1
        job = self.new_job(self.drill, self.saw, self.lamp, name=True)
        self.call("post", f"jobs/{job.pk}/again/", {"uuid": str(uuid4())}, status=409)
        self.work()
        self.fake.state.hangs_up_after = None
        order = {"uuid": str(uuid4()), "labels": [2, 1]}
        new = self.call("post", f"jobs/{job.pk}/again/", order, status=201)
        self.assertEqual(self.call("post", f"jobs/{job.pk}/again/", order)["uuid"], new["uuid"])
        self.work()
        self.assertEqual(len(self.printed), 3)
        names = [label["name"] for label in self.call("get", f"jobs/{new['uuid']}/")["labels"]]
        self.assertEqual(names, ["Säge Q", "Lamp"])
        for labels in ([3], [0, 0], [-1], []):
            self.call("post", f"jobs/{job.pk}/again/", {"uuid": str(uuid4()), "labels": labels}, status=400)

    def test_again_only_with_entries_that_are_still_there(self):
        job = self.new_job(self.drill, self.saw)
        self.work()
        self.saw.inventory = self.elsewhere
        self.saw.save()
        self.call("post", f"jobs/{job.pk}/again/", {"uuid": str(uuid4())}, status=400)
        self.call("post", f"jobs/{job.pk}/again/", {"uuid": str(uuid4()), "labels": [0]}, status=201)

    def test_again_after_the_printer_got_another_tape(self):
        job = self.new_job(layout="compact")
        self.work()
        LabelPrinter.objects.update(media="tze-9-360")
        new = self.call("post", f"jobs/{job.pk}/again/", {"uuid": str(uuid4())}, status=201)
        self.assertEqual(PrintJob.objects.get(pk=new["uuid"]).layout, "narrow")

    def test_at_most_twenty_jobs_wait(self):
        for _ in range(20):
            self.new_job()
        self.assertEqual(self.call("post", "jobs/", self.order(), status=409)["code"], "printer_queue_full")

    def test_without_the_scheduler_the_page_says_so(self):
        with patch("modules.label_printers.jobs.worker_running", return_value=False):
            self.assertEqual(self.call("post", "jobs/", self.order(), status=503)["code"], "printing_not_running")
        self.assertFalse(PrintJob.objects.exists())

    def test_scopes_of_api_keys(self):
        reader, writer = self.key("read"), self.key("write")
        self.call("get", f"printers/?inventory={self.inventory.pk}", client=reader)
        self.call("post", "jobs/", self.order(), client=reader, status=403)
        job = self.call("post", "jobs/", self.order(), client=writer, status=201)
        self.call("get", f"jobs/{job['uuid']}/", client=reader)
        self.call("post", f"jobs/{job['uuid']}/cancel/", client=reader, status=403)
        self.call("post", f"jobs/{job['uuid']}/cancel/", client=writer)

    def test_nobody_without_a_login(self):
        for method, path in (("get", "printers/"), ("get", "jobs/"), ("post", "jobs/"), ("get", "administration/printers/")):
            self.assertIn(getattr(APIClient(), method)(f"/api/label-printers/{path}").status_code, (401, 403))

    def test_the_module_is_off(self):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = []
        settings.save()
        self.call("get", f"printers/?inventory={self.inventory.pk}", status=404)

    def test_a_new_entry_prints_nothing(self):
        client = APIClient()
        client.force_authenticate(self.anna)
        for caller in (client, self.key("write")):
            response = caller.post("/api/entries/", {"name": "New", "type": "article", "inventory": str(self.inventory.pk)}, format="json")
            self.assertEqual(response.status_code, 201, response.content)
        self.assertFalse(PrintJob.objects.exists())


@override_settings(LABEL_PRINTERS_ALLOWED_NETWORKS=(*THIS_COMPUTER, *PRIVATE_NETWORKS))
class AdministrationTests(PrinterTestCase):
    path = "administration/printers/"

    def new(self, status=201, **values):
        data = {"name": "New", "host": "192.168.20.7", "media": "tze-24-360", "inventories": [str(self.inventory.pk)], **values}
        return self.call("post", self.path, data, user=self.admin, status=status)

    def test_only_instance_administrators_who_are_signed_in(self):
        one = f"{self.path}{self.printer.pk}/"
        requests = (
            ("get", self.path), ("post", self.path), ("patch", one), ("delete", one), ("post", f"{one}look/"), ("post", f"{one}test/"),
        )
        for method, path in requests:
            with self.subTest(method=method, path=path):
                self.assertEqual(self.call(method, path, {}, status=403)["code"], "instance_admin_required")
                self.call(method, path, {}, client=self.key("admin", self.admin), status=403)
        self.assertEqual(self.fake.state.connections, 0)

    def test_setting_up_changing_and_deleting(self):
        printer = self.new(half_cut=False)
        self.assertEqual((printer["host"], printer["half_cut"], printer["enabled"]), ("192.168.20.7", False, True))
        one = f"{self.path}{printer['uuid']}/"
        changed = self.call("patch", one, {"inventories": [str(self.elsewhere.pk)], "host": " printer.lan "}, user=self.admin)
        self.assertEqual((changed["host"], changed["inventories"]), ("printer.lan", [str(self.elsewhere.pk)]))
        listed = self.call("get", self.path, user=self.admin)
        self.assertEqual([row["name"] for row in listed["printers"]], ["New", "Tape"])
        self.assertEqual([row["name"] for row in listed["inventories"]], ["Elsewhere", "Workshop"])
        self.assertEqual([row["width_mm"] for row in listed["media"]], [36, 24, 18, 12, 9])
        self.call("delete", one, user=self.admin, status=204)
        self.assertEqual(LabelPrinter.objects.count(), 1)

    @override_settings(LABEL_PRINTERS_ALLOWED_NETWORKS=())
    def test_addresses_that_are_refused(self):
        for host in (
            "8.8.8.8", "169.254.169.254", "0.0.0.1", "::1", "224.0.0.1", "192.168.1.7:9100", "http://192.168.1.7",
            "printer/path", "user@printer", "-printer", "printer lan", "::ffff:8.8.8.8",
        ):
            with self.subTest(host=host):
                self.assertEqual(self.new(host=host, status=400)["code"], "printer_address_refused")
        self.new(name="", status=400)
        self.new(host="", status=400)
        self.new(media="other", status=400)

    def test_another_tape_forgets_what_was_wrong(self):
        LabelPrinter.objects.update(last_error="wrong_label", tells_state=True)
        one = f"{self.path}{self.printer.pk}/"
        self.assertEqual(self.call("patch", one, {"name": "Tape 2"}, user=self.admin)["last_error"], "wrong_label")
        changed = self.call("patch", one, {"media": "tze-24-360"}, user=self.admin)
        self.assertEqual((changed["last_error"], changed["tells_state"]), ("", None))

    def test_a_new_name_keeps_what_the_printer_has_told_meanwhile(self):
        with meanwhile(lambda: LabelPrinter.objects.update(last_error="wrong_label", tells_state=True)):
            changed = self.call("patch", f"{self.path}{self.printer.pk}/", {"name": "Tape 2"}, user=self.admin)
        self.assertEqual((changed["name"], changed["last_error"], changed["tells_state"]), ("Tape 2", "wrong_label", True))

    def test_a_look_at_the_printer(self):
        one = f"{self.path}{self.printer.pk}/look/"
        self.assertEqual(self.call("post", one, user=self.admin), {
            "reachable": True, "tells_state": True, "width_mm": 36, "error": None,
        })
        self.fake.state.width_mm = 12
        self.assertEqual(self.call("post", one, user=self.admin)["error"], {
            "code": "wrong_label", "params": {"needed": 36, "loaded": 12},
        })
        self.fake.state.tells = False
        self.assertEqual(self.call("post", one, user=self.admin), {
            "reachable": True, "tells_state": False, "width_mm": None, "error": None,
        })
        LabelPrinter.objects.update(host="nowhere.invalid")
        self.assertEqual(self.call("post", one, user=self.admin)["error"]["code"], "unknown_host")
        self.assertEqual(self.printed, [])

    def test_a_test_label_also_on_a_printer_that_is_off(self):
        LabelPrinter.objects.update(enabled=False)
        order = {"uuid": str(uuid4())}
        job = self.call("post", f"{self.path}{self.printer.pk}/test/", order, user=self.admin, status=201)
        self.call("post", f"{self.path}{self.printer.pk}/test/", order, user=self.admin)
        self.work()
        self.assertEqual(len(self.printed), 1)
        self.assertEqual(self.call("get", f"jobs/{job['uuid']}/", user=self.admin)["state"], "sent")
        self.call("get", f"jobs/{job['uuid']}/", status=404)
