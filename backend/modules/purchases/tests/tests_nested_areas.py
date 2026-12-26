"""The value and the insurance report of areas that have areas inside."""

from .tests_report import ReportTestCase


class NestedAreaValueTests(ReportTestCase):
    """Space has a sub-area Workshop with a box."""

    def setUp(self):
        super().setUp()
        self.space = self.entry("Space", entry_type="area")
        self.workshop = self.entry("Workshop", self.space, entry_type="area")
        box = self.entry("Box", self.workshop, entry_type="box")
        self.entry("Saw", box)
        self.entry("Broom", self.space)

    def test_the_report_counts_sub_areas_to_their_top_level_area(self):
        report = self.report()
        self.assertEqual(
            [(group.name, [(row.name, row.place) for row in group.rows]) for group in report.groups],
            [("Space", [("Broom", []), ("Saw", ["Workshop", "Box"])]), (None, [("Clamp", [])])],
        )
        only = self.report(area=self.space)
        self.assertEqual([row.name for row in only.groups[0].rows], ["Broom", "Saw"])

    def test_only_top_level_areas_can_be_chosen_and_are_listed(self):
        self.assertEqual(self.download(area=str(self.workshop.pk)).status_code, 400)
        response = self.call(self.viewer, "get", f"{self.base}value/")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual([area["name"] for area in response.json()["areas"]], ["Space"])
