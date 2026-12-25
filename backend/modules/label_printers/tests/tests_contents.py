"""Labels that list what is in a box, from the order to the tape."""

from uuid import uuid4

from inventory.labels import MEDIA, LabelContent, render_label
from inventory.models import InventoryEntry, Label

from .. import brother_pt
from ..models import LabelPrinter, PrintJob
from .base import PrinterTestCase


class ContentsTests(PrinterTestCase):
    def setUp(self):
        super().setUp()
        self.area = self.place("Cellar", "area")
        self.box = self.place("Camping", "box", self.area)
        for name in ("Tent", "Stove", "工具"):
            self.place(name, "article", self.box)

    def place(self, name, kind, parent=None):
        return InventoryEntry.objects.create(name=name, type=kind, parent=parent, inventory=self.inventory)

    def expected(self, label, layout, media):
        """The picture of a label of a job, made from what the job has stored."""
        content = LabelContent(
            label["value"], label["identifier"], label["name"], True, tuple(label.get("lines", ())), label.get("more", 0),
        )
        return render_label(content, layout, media).image.convert("1").tobytes()

    def test_every_tape_and_layout(self):
        for media in brother_pt.SUPPORTED_MEDIA:
            LabelPrinter.objects.update(media=media)
            self.fake.state.width_mm = MEDIA[media].width_mm
            for layout in MEDIA[media].layouts:
                with self.subTest(media=media, layout=layout):
                    self.printed.clear()
                    job = self.new_job(self.box, layout=layout, name=True, contents=True)
                    self.assertEqual((job.labels[0]["lines"], job.labels[0]["more"]), (["Stove", "Tent", "??"], 0))
                    self.assertEqual(self.work(job), ("sent", ""))
                    self.assertEqual(self.printed[0].image.convert("1").tobytes(), self.expected(job.labels[0], layout, media))

    def test_what_is_printed_is_the_state_at_the_order(self):
        for number in range(200):
            self.place(f"Peg {number:03}", "article", self.box)
        job = self.new_job(self.box, contents=True)
        self.assertEqual(len(job.labels[0]["lines"]) + job.labels[0]["more"], 203)
        InventoryEntry.objects.filter(parent=self.box).delete()
        self.work()
        self.assertEqual(self.printed[0].image.convert("1").tobytes(), self.expected(job.labels[0], "large", "tze-36-360"))

    def test_a_job_from_before_there_were_contents(self):
        job = self.new_job(self.drill, name=True)
        self.assertEqual((job.labels[0]["lines"], job.labels[0]["more"]), ([], 0))
        old = {key: value for key, value in job.labels[0].items() if key not in ("lines", "more")}
        PrintJob.objects.filter(pk=job.pk).update(labels=[old])
        self.assertEqual(self.work(job), ("sent", ""))
        again = self.call("post", f"jobs/{job.pk}/again/", {"uuid": str(uuid4())}, status=201)
        self.assertEqual(self.work(PrintJob.objects.get(pk=again["uuid"])), ("sent", ""))
        plain = render_label(LabelContent(old["value"], old["identifier"], "Drill", True), "large", "tze-36-360").image
        self.assertEqual([page.image.convert("1").tobytes() for page in self.printed], [plain.tobytes()] * 2)

    def test_again_on_narrower_tape_counts_what_doesnt_fit_any_more(self):
        for number in range(30):
            self.place(f"Peg {number}", "article", self.box)
        job = self.new_job(self.box, contents=True)
        self.work()
        LabelPrinter.objects.update(media="tze-9-360")
        self.fake.state.width_mm = 9
        new = PrintJob.objects.get(pk=self.call("post", f"jobs/{job.pk}/again/", {"uuid": str(uuid4())}, status=201)["uuid"])
        self.assertEqual(self.work(new), ("sent", ""))
        self.assertLess(self.printed[1].image.height, self.printed[0].image.height)

    def test_only_containers(self):
        for entries in ((self.drill,), (self.box, self.drill)):
            answer = self.call("post", "jobs/", self.order(*entries, contents=True), status=400)
            self.assertEqual((answer["code"], answer["params"]["parameter"]), ("invalid_parameter", "contents"))
        self.call("post", "jobs/", self.order(self.box, contents="yes"), status=400)
        self.assertFalse(PrintJob.objects.exists() or Label.objects.exists())

    def test_the_list_of_jobs_doesnt_get_the_names(self):
        job = self.new_job(self.box, contents=True)
        self.assertEqual(self.call("get", f"jobs/{job.pk}/")["labels"], [
            {"entry": str(self.box.pk), "identifier": job.labels[0]["identifier"], "name": ""},
        ])
