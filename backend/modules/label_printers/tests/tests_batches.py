"""Printing the free codes of a batch (inventory/label_batches.py)."""

from unittest.mock import patch
from uuid import uuid4

from inventory.label_batches import assign_label, create_batch
from inventory.labels import LabelContent, render_label
from inventory.models import Label

from ..models import PrintJob
from .base import PrinterTestCase


class PrintBatchTests(PrinterTestCase):
    def setUp(self):
        super().setUp()
        self.batch = create_batch(self.inventory, 5, self.anna)
        self.labels = list(self.batch.labels.order_by("pk"))

    def batch_order(self, **values):
        order = self.order(batch=str(self.batch.pk), **values)
        del order["uuids"]
        return order

    def print_batch(self, **values):
        return self.call("post", "jobs/", self.batch_order(**values), status=201)

    @staticmethod
    def codes(job):
        return [label["code"] for label in PrintJob.objects.get(pk=job["uuid"]).labels]

    def test_every_free_code_is_printed_once(self):
        assign_label(self.labels[1], self.drill)
        job = self.print_batch()
        self.assertEqual(self.codes(job), [label.code for label in self.labels if label != self.labels[1]])
        self.assertIsNone(job["next_after"])
        self.work()
        self.assertEqual(self.call("get", f"jobs/{job['uuid']}/")["state"], "sent")
        self.assertEqual(len(self.printed), 4)
        self.assertEqual(Label.objects.filter(entry=None).count(), 4)

    def test_the_label_shows_the_code_as_the_inventory_writes_it(self):
        self.inventory.label_code_grouping = "2-2-2-2"
        self.inventory.save()
        job = PrintJob.objects.get(pk=self.print_batch()["uuid"])
        shown = job.labels[0]
        code = self.labels[0].code
        self.assertEqual(shown["identifier"], "-".join(code[at:at + 2] for at in range(0, 8, 2)))
        self.assertEqual(shown["value"], f"HTTPS://INVENTORY.EXAMPLE/I/{code}")
        self.assertIsNone(shown["entry"])
        # The same picture as in the ZIP.
        content = LabelContent(shown["value"], shown["identifier"], "", label_code=True)
        self.assertTrue(render_label(content, job.layout, self.printer.media).image)

    def test_a_long_batch_comes_in_parts(self):
        with patch("modules.label_printers.views.MAX_LABELS", 2):
            first = self.print_batch()
            self.assertEqual(first["next_after"], self.labels[1].pk)
            # Assigning one in between skips none of the others.
            assign_label(self.labels[0], self.drill)
            second = self.print_batch(after=first["next_after"])
            third = self.print_batch(after=second["next_after"])
        self.assertIsNone(third["next_after"])
        self.assertEqual(
            self.codes(first) + self.codes(second) + self.codes(third), [label.code for label in self.labels],
        )

    def test_a_repeated_request_gives_the_same_job_and_where_the_next_part_starts(self):
        with patch("modules.label_printers.views.MAX_LABELS", 2):
            order = self.batch_order()
            first = self.call("post", "jobs/", order, status=201)
            again = self.call("post", "jobs/", order)
        self.assertEqual((again["uuid"], again["next_after"]), (first["uuid"], first["next_after"]))
        self.assertEqual(PrintJob.objects.count(), 1)

    def test_printing_again_leaves_out_what_is_on_something_by_now(self):
        job = self.print_batch()
        self.work()
        assign_label(self.labels[0], self.drill)
        new = self.call("post", f"jobs/{job['uuid']}/again/", {"uuid": str(uuid4())}, status=201)
        self.assertEqual(self.codes(new), [label.code for label in self.labels[1:]])
        self.call("post", f"jobs/{job['uuid']}/again/", {"uuid": str(uuid4()), "labels": [0]}, status=400)

    def test_a_void_batch_is_not_printed_again(self):
        job = self.print_batch()
        self.work()
        self.batch.delete()
        self.call("post", f"jobs/{job['uuid']}/again/", {"uuid": str(uuid4())}, status=400)

    def test_a_waiting_job_doesnt_print_what_is_on_something_by_now(self):
        job = self.print_batch()
        assign_label(self.labels[0], self.drill)
        self.work()
        self.assertEqual(self.printed, [])
        after = self.call("get", f"jobs/{job['uuid']}/")
        self.assertEqual((after["state"], after["error"]["code"]), ("failed", "codes_not_free"))
        new = self.call("post", f"jobs/{job['uuid']}/again/", {"uuid": str(uuid4())}, status=201)
        self.work()
        self.assertEqual(self.call("get", f"jobs/{new['uuid']}/")["state"], "sent")
        self.assertEqual(len(self.printed), 4)

    def test_a_waiting_job_doesnt_print_a_void_batch(self):
        job = self.print_batch()
        self.batch.delete()
        self.work()
        self.assertEqual(self.printed, [])
        self.assertEqual(self.call("get", f"jobs/{job['uuid']}/")["state"], "failed")

    def test_refused(self):
        other = create_batch(self.elsewhere, 1)
        self.call("post", "jobs/", {**self.batch_order(), "batch": str(other.pk)}, status=400)
        self.call("post", "jobs/", {**self.batch_order(), "batch": str(uuid4())}, status=400)
        self.call("post", "jobs/", self.batch_order(copies=2), status=400)
        self.call("post", "jobs/", self.batch_order(after=self.labels[-1].pk), status=400)
        self.call("post", "jobs/", self.batch_order(), user=self.stranger, status=400)
        self.assertEqual(PrintJob.objects.count(), 0)
