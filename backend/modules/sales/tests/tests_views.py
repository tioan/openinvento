import tempfile
from datetime import timedelta
from pathlib import Path
from unittest import mock

from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from account_auth.models import CustomUser
from inventory.models import Inventory
from modules.daily_jobs import get_module_daily_jobs
from test_support import CREDENTIAL

from ..models import KitOffer, Offer, SalesSettings, ViewCount
from ..view_counts import delete_old_views
from .tests_public import PublicTestCase

NOTHING = {period: {"views": 0, "visitors": 0} for period in ("month", "year")}


class ViewCountTests(PublicTestCase):
    def setUp(self):
        super().setUp()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        settings = override_settings(CACHE_DIR=directory.name)
        settings.enable()
        self.addCleanup(settings.disable)
        self.token = self.publish()
        self.client.patch(self.url(), {"count_views": True}, format="json")

    def open(self, item=None, client=None, address="203.0.113.5", browser="Browser A"):
        response = (client or self.visitor).post(
            f"/api/sales/public/{self.token}/views/", {"offer": str(item.public_id)} if item else {}, format="json",
            headers={"User-Agent": browser}, REMOTE_ADDR=address,
        )
        self.assertEqual(response.status_code, 204, response.content)

    def totals(self):
        return self.client.get(self.url("views/")).json()

    def page(self):
        numbers = self.totals()["page"]["month"]
        return numbers["views"], numbers["visitors"]

    def files(self):
        return [path for path in self.directory.rglob("*") if path.is_file()]

    def test_a_visitor_counts_once_a_day_and_every_view_counts(self):
        self.assertTrue(self.seen()["counts_views"])
        for browser, address in (
            ("Browser A", "203.0.113.5"), ("Browser A", "203.0.113.5"), ("Browser B", "203.0.113.5"),
            ("Browser A", "203.0.113.6"), ("Browser A", "2001:db8::1"), ("Browser A", "2001:db8::2"),
        ):
            self.open(address=address, browser=browser)
        self.assertEqual(self.page(), (6, 4))

    def test_the_next_day_starts_anew(self):
        self.open()
        tomorrow = timezone.localdate() + timedelta(days=1)
        stray = self.directory / "sales-visitors" / ".DS_Store"
        stray.touch()
        with mock.patch("modules.sales.view_counts.timezone.localdate", return_value=tomorrow):
            delete_old_views()
            self.assertEqual(self.files(), [stray])
            self.open()
            self.assertEqual(self.page(), (2, 2))

    def test_offers_and_kits_have_their_own_numbers(self):
        self.open()
        self.open(Offer.objects.get())
        self.open(Offer.objects.get())
        self.open(KitOffer.objects.get())
        once, twice = {"views": 1, "visitors": 1}, {"views": 2, "visitors": 1}
        self.assertEqual(self.totals(), {
            "page": {"month": once, "year": once},
            "offers": {str(self.article.pk): {"month": twice, "year": twice}},
            "kits": {str(KitOffer.objects.get().pk): {"month": once, "year": once}},
        })

    def test_nothing_identifies_a_visitor(self):
        self.open()
        names = " ".join(str(path) for path in self.directory.rglob("*"))
        self.assertNotIn("203.0.113.5", names)
        # The secret, and one empty file for the visitor.
        self.assertEqual(sorted(path.stat().st_size for path in self.files()), [0, 32])
        self.assertEqual(
            {field.name for field in ViewCount._meta.get_fields()},
            {"id", "inventory", "day", "offer", "kit_offer", "views", "visitors"},
        )

    def test_members_do_not_count_but_other_users_do(self):
        for user, expected in ((self.member, (0, 0)), (CustomUser.objects.create_user("guest", password=CREDENTIAL), (1, 1))):
            client = APIClient()
            client.force_login(user)
            self.open(client=client)
            self.assertEqual(self.page(), expected)

    def test_only_counts_while_switched_on_and_public(self):
        self.client.patch(self.url(), {"count_views": False}, format="json")
        self.open()
        self.assertEqual(self.files(), [])
        self.assertFalse(ViewCount.objects.exists())
        self.client.delete(self.url("public/"))
        self.assertEqual(self.visitor.post(f"/api/sales/public/{self.token}/views/").status_code, 404)

    def test_what_visitors_do_not_see_is_not_counted(self):
        offer = Offer.objects.get()
        Offer.objects.update(ended_at=timezone.now())
        self.open(offer)
        self.assertFalse(ViewCount.objects.exists())

    def test_periods_and_deleting_after_a_year(self):
        today = timezone.localdate()
        for days in (0, 29, 30, 364, 365):
            ViewCount.objects.create(inventory=self.inventory, day=today - timedelta(days=days), views=2, visitors=1)
        year = {"month": {"views": 4, "visitors": 2}, "year": {"views": 8, "visitors": 4}}
        self.assertEqual(self.totals()["page"], year)
        delete_old_views()
        self.assertEqual(ViewCount.objects.count(), 4)
        self.assertEqual(self.totals()["page"], year)
        self.assertIn(delete_old_views, [job.job for job in get_module_daily_jobs()])

    def test_members_read_the_numbers_and_only_the_owner_changes_them(self):
        self.open()
        client = self.as_user(self.member)
        self.assertEqual(self.page(), (1, 1))
        self.assertEqual(client.delete(self.url("views/")).status_code, 403)
        self.assertEqual(client.patch(self.url(), {"count_views": False}, format="json").status_code, 403)
        self.as_user(CustomUser.objects.create_user("outsider", password=CREDENTIAL))
        self.assertEqual(self.client.get(self.url("views/")).status_code, 404)
        self.assertEqual(self.visitor.get(self.url("views/")).status_code, 401)

    def test_deleting_starts_from_zero_and_leaves_other_inventories(self):
        other = Inventory.objects.create(name="Other")
        ViewCount.objects.create(inventory=other, day=timezone.localdate(), views=1)
        self.open()
        self.assertEqual(self.client.delete(self.url("views/")).status_code, 204)
        self.assertEqual(self.totals(), {"page": NOTHING, "offers": {}, "kits": {}})
        self.assertEqual(ViewCount.objects.get().inventory, other)
        self.open()
        self.assertEqual(self.page(), (1, 1))

    def test_an_article_in_another_inventory_starts_from_zero(self):
        self.open(Offer.objects.get())
        other = Inventory.objects.create(name="Other")
        other.users.add(self.member)
        Offer.objects.update(inventory=other)
        self.as_user(self.member)
        self.assertEqual(self.client.get(f"/api/sales/inventories/{other.pk}/views/").json()["offers"], {})
        self.assertTrue(SalesSettings.objects.get().count_views)
