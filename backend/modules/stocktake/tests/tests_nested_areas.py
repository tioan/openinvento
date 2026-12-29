"""Stocktakes and reminders with areas inside areas."""

from datetime import timedelta

from django.utils import timezone

from account_auth.models import ModuleSetting, Notification

from ..reminders import send_reminders
from .tests_checks import ChecksTestCase


class NestedAreaStocktakeTests(ChecksTestCase):
    """The basement also has an area Corner with a crate and a broom."""

    def setUp(self):
        super().setUp()
        self.corner = self.entry("Corner", "area", self.basement)
        self.crate = self.entry("Crate", "box", self.corner)
        self.broom = self.entry("Broom", parent=self.corner)

    def test_a_stocktake_of_an_area_has_what_is_in_its_sub_areas(self):
        self.start(self.basement)
        self.assertEqual(self.names(), ["Box", "Broom", "Crate", "Drill", "Inner box", "Screw"])
        self.assertEqual(self.line(self.broom)["expected_path"], ["Basement", "Corner"])

    def test_a_stocktake_of_a_sub_area_has_only_what_is_in_it(self):
        self.start(self.corner)
        self.assertEqual(self.names(), ["Broom", "Crate"])

    def test_an_area_and_its_sub_area_are_not_checked_at_the_same_time(self):
        self.start(self.basement)
        answer = self.start(self.corner, status=409)
        self.assertEqual(answer["code"], "stocktake_overlaps")

    def test_only_top_level_areas_are_reminded_of_and_their_sub_areas_count(self):
        ModuleSetting.objects.update_or_create(
            module="stocktake", inventory=self.inventory, key="interval", defaults={"value": "3"},
        )
        entries = self.inventory.entries.all()
        entries.update(created_at=timezone.now() - timedelta(days=100))
        send_reminders()
        titles = sorted(note.title for note in Notification.objects.filter(user=self.anna))
        self.assertEqual(titles, ["Stocktake due: Attic", "Stocktake due: Basement"])
        # A stocktake of the basement has checked the sub-area as well.
        self.start(self.basement)
        self.act("finish")
        send_reminders()
        self.assertEqual(
            [note.title for note in Notification.objects.filter(user=self.anna)], ["Stocktake due: Attic"],
        )
