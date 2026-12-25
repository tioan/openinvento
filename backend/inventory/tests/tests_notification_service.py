from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from account_auth.models import CustomUser, Notification
from inventory.jobs.date_field_sync import sync_date_field_notifications
from inventory.jobs.low_stock_sync import sync_low_stock_notifications
from modules import notify
from test_support import CREDENTIAL

from ..models import ArticleFieldValue, CategoryField, Inventory, InventoryEntry


class SyncJobNotificationTests(TestCase):
	"""The daily jobs notify through account_auth.services.notify_users, once per article."""

	def setUp(self):
		self.events = []
		patcher = patch.dict(notify._handlers, {"test": self.events.append}, clear=True)
		patcher.start()
		self.addCleanup(patcher.stop)
		self.member = CustomUser.objects.create_user(username="sync-owner", password=CREDENTIAL)
		self.second = CustomUser.objects.create_user(username="sync-second", password=CREDENTIAL)
		self.admin = CustomUser.objects.create_user(username="sync-admin", password=CREDENTIAL, is_superuser=True)
		self.stranger = CustomUser.objects.create_user(username="sync-stranger", password=CREDENTIAL)
		self.inventory = Inventory.objects.create(name="Home")
		self.inventory.users.add(self.member, self.second)

	def low_article(self):
		article = InventoryEntry.objects.create(
			inventory=self.inventory, type="article", name="Batteries", quantity=1, stock_tracking=True,
		)
		field = CategoryField.objects.get(inventory=self.inventory, key="minimum_quantity")
		ArticleFieldValue.objects.create(entry=article, field=field, value=5)
		return article

	def notified(self, kind):
		return set(Notification.objects.filter(kind=kind).values_list("user__username", flat=True))

	def test_low_stock_notifies_members_and_admins_with_one_event(self):
		article = self.low_article()
		sync_low_stock_notifications()

		self.assertEqual(self.notified("low_stock"), {"sync-owner", "sync-second", "sync-admin"})
		notification = Notification.objects.get(user=self.member)
		self.assertEqual(notification.source_key, f"low-stock:article:{article.uuid}")
		self.assertEqual(notification.link, f"/app/articles/{article.uuid}")
		self.assertEqual(notification.metadata["minimum_quantity"], 5)
		self.assertEqual(len(self.events), 1)
		self.assertEqual((self.events[0].inventory, self.events[0].entry), (self.inventory, article))

	def test_low_stock_is_an_event_again_after_it_recovered(self):
		article = self.low_article()
		sync_low_stock_notifications()
		sync_low_stock_notifications()
		self.assertEqual(Notification.objects.filter(user=self.member).count(), 1)
		self.assertEqual(len(self.events), 1)

		InventoryEntry.objects.filter(pk=article.pk).update(quantity=9)
		sync_low_stock_notifications()
		self.assertFalse(Notification.objects.exists())

		InventoryEntry.objects.filter(pk=article.pk).update(quantity=2)
		sync_low_stock_notifications()
		self.assertEqual(len(self.events), 2)
		self.assertTrue(self.events[1].is_new)

	def test_low_stock_is_removed_for_somebody_who_left(self):
		self.low_article()
		sync_low_stock_notifications()
		self.inventory.users.remove(self.second)
		sync_low_stock_notifications()
		self.assertEqual(self.notified("low_stock"), {"sync-owner", "sync-admin"})

	def test_date_reminder_notifies_members_and_admins_with_one_event(self):
		article = InventoryEntry.objects.create(inventory=self.inventory, type="article", name="Milk")
		field = CategoryField.objects.create(
			inventory=self.inventory, label="Expiry date", key="expiry-date", field_type="date",
		)
		today = timezone.localdate().isoformat()
		ArticleFieldValue.objects.create(entry=article, field=field, value=today, notify_on_date=True)

		sync_date_field_notifications()
		sync_date_field_notifications()

		self.assertEqual(self.notified("date_reminder"), {"sync-owner", "sync-second", "sync-admin"})
		notification = Notification.objects.get(user=self.member)
		self.assertEqual(notification.source_key, f"date-field:article:{article.uuid}:field:{field.uuid}:{today}")
		self.assertEqual(notification.link, f"/app/articles/{article.uuid}")
		self.assertEqual(len(self.events), 1)
