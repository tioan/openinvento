from dataclasses import replace
from unittest.mock import patch

from django.core import checks
from django.test import TestCase

from account_auth.models import CustomUser, Notification
from account_auth.services import create_notification, notify_users
from inventory.models import Inventory
from modules import notify
from test_support import CREDENTIAL

from ..checks import check_module_kinds, check_module_notification_kinds
from ..registry import get_available_modules


class NotifyHookTests(TestCase):
    def setUp(self):
        self.events = []
        patcher = patch.dict(notify._handlers, {"test": self.events.append}, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.anna = CustomUser.objects.create_user(username="anna", password=CREDENTIAL)
        self.ben = CustomUser.objects.create_user(username="ben", password=CREDENTIAL)
        self.inventory = Inventory.objects.create(name="Home")

    def notify(self, users, **kwargs):
        return notify_users(users, kind="low_stock", title="Low", inventory=self.inventory, **kwargs)

    def test_several_users_are_one_event(self):
        notifications = self.notify([self.anna, self.ben], message="3 left")
        self.assertEqual(len(self.events), 1)
        event = self.events[0]
        self.assertEqual(event.created, tuple(notifications))
        self.assertEqual((event.kind, event.title, event.message), ("low_stock", "Low", "3 left"))
        self.assertEqual(event.inventory, self.inventory)
        self.assertTrue(event.is_new)

    def test_a_repeated_source_key_is_no_event(self):
        self.notify([self.anna], source_key="a")
        self.notify([self.anna], source_key="a", message="changed")
        self.assertEqual(len(self.events), 1)
        self.assertEqual(Notification.objects.get().message, "changed")

    def test_a_new_member_does_not_make_it_new_again(self):
        self.notify([self.anna], source_key="a")
        self.notify([self.anna, self.ben], source_key="a")
        self.assertEqual([n.user for n in self.events[1].created], [self.ben])
        self.assertFalse(self.events[1].is_new)

    def test_nobody_to_notify_is_no_event(self):
        self.assertEqual(self.notify([]), [])
        self.assertEqual(self.events, [])

    def test_create_notification_is_an_event_without_inventory(self):
        notification = create_notification(self.anna, kind="low_stock", title="Low")
        self.assertEqual(self.events[0].created, (notification,))
        self.assertIsNone(self.events[0].inventory)

    def test_a_failing_handler_keeps_the_notification_and_the_other_handlers(self):
        def fail(event):
            Inventory.objects.create(name="Leftover")
            raise RuntimeError("broken")

        handlers = {"broken": fail, "test": self.events.append}
        with patch.dict(notify._handlers, handlers, clear=True), self.assertLogs("modules.notify", "ERROR") as logs:
            self.notify([self.anna])
        self.assertIn("broken", logs.output[0])
        self.assertEqual(Notification.objects.count(), 1)
        self.assertEqual(len(self.events), 1)
        # The savepoint undid what the handler had stored before it failed.
        self.assertFalse(Inventory.objects.filter(name="Leftover").exists())


class RegistrationTests(TestCase):
    def test_core_and_module_kinds(self):
        kinds = {kind.kind: kind.module for kind in notify.get_notification_kinds()}
        self.assertIsNone(kinds["low_stock"])
        self.assertIsNone(kinds["date_reminder"])
        self.assertIsNone(kinds["update_available"])
        self.assertEqual(kinds["publicpage"], "publicpage")

    def test_a_kind_and_a_handler_belong_to_one_owner(self):
        with patch.dict(notify._kinds), patch.dict(notify._handlers):
            notify.register_notification_kind("low_stock")
            with self.assertRaises(ValueError):
                notify.register_notification_kind("low_stock", module="loans")
            notify.register_notification_handler("x", print)
            notify.register_notification_handler("x", print)
            with self.assertRaises(ValueError):
                notify.register_notification_handler("x", repr)

    def test_a_module_with_kinds_must_list_notify(self):
        publicpage = next(module for module in get_available_modules() if module.name == "publicpage")
        kinds = notify.get_notification_kinds()
        self.assertEqual(check_module_kinds(publicpage, kinds), [])
        quiet = replace(publicpage, manifest=replace(publicpage.manifest, uses=("entry-card", "public-page")))
        errors = check_module_kinds(quiet, kinds)
        self.assertEqual([error.id for error in errors], ["modules.E002"])
        self.assertIn("'publicpage'", errors[0].msg)

    def test_the_check_is_registered_and_passes(self):
        self.assertIn(check_module_notification_kinds, checks.registry.registry.get_checks())
        self.assertEqual(check_module_notification_kinds(), [])
