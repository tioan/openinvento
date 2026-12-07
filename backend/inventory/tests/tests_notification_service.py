from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from account_auth.models import CustomUser, Notification
from inventory.jobs.date_field_sync import sync_date_field_notifications
from inventory.jobs.low_stock_sync import sync_low_stock_notifications
from test_support import CREDENTIAL

from ..models import ArticleFieldValue, CategoryField, Inventory, InventoryEntry


class SyncJobsUseNotificationServiceTests(TestCase):
	"""Sync jobs must create notifications through account_auth.services.create_notification."""

	def setUp(self):
		self.user = CustomUser.objects.create_user(username="sync-owner", password=CREDENTIAL)
		self.inventory = Inventory.objects.create(name="Home")
		self.inventory.users.add(self.user)

	def test_low_stock_sync_uses_create_notification(self):
		article = InventoryEntry.objects.create(
			inventory=self.inventory, type="article", name="Batteries", quantity=1, stock_tracking=True,
		)
		field = CategoryField.objects.get(inventory=self.inventory, key="minimum_quantity")
		ArticleFieldValue.objects.create(entry=article, field=field, value=5)

		with patch("inventory.jobs.low_stock_sync.create_notification") as create_notification:
			sync_low_stock_notifications(self.user)

		create_notification.assert_called_once()
		args, kwargs = create_notification.call_args
		self.assertEqual(args, (self.user,))
		self.assertEqual(kwargs["kind"], "low_stock")
		self.assertEqual(kwargs["source_key"], f"low-stock:article:{article.uuid}")
		self.assertEqual(kwargs["link"], f"/app/articles/{article.uuid}")
		self.assertEqual(kwargs["metadata"]["minimum_quantity"], 5)

	def test_low_stock_sync_keeps_creating_one_idempotent_notification(self):
		article = InventoryEntry.objects.create(
			inventory=self.inventory, type="article", name="Batteries", quantity=1, stock_tracking=True,
		)
		field = CategoryField.objects.get(inventory=self.inventory, key="minimum_quantity")
		ArticleFieldValue.objects.create(entry=article, field=field, value=5)

		sync_low_stock_notifications(self.user)
		sync_low_stock_notifications(self.user)

		self.assertEqual(Notification.objects.filter(user=self.user, kind="low_stock").count(), 1)

	def test_date_field_sync_uses_create_notification(self):
		article = InventoryEntry.objects.create(inventory=self.inventory, type="article", name="Milk")
		field = CategoryField.objects.create(
			inventory=self.inventory, label="Expiry date", key="expiry-date", field_type="date",
		)
		today = timezone.localdate().isoformat()
		ArticleFieldValue.objects.create(entry=article, field=field, value=today, notify_on_date=True)

		with patch("inventory.jobs.date_field_sync.create_notification") as create_notification:
			sync_date_field_notifications(self.user)

		create_notification.assert_called_once()
		args, kwargs = create_notification.call_args
		self.assertEqual(args, (self.user,))
		self.assertEqual(kwargs["kind"], "date_reminder")
		self.assertEqual(kwargs["source_key"], f"date-field:article:{article.uuid}:field:{field.uuid}:{today}")
		self.assertEqual(kwargs["link"], f"/app/articles/{article.uuid}")
