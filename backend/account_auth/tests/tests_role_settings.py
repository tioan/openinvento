"""The switches with which an inventory changes what a role may do (see InventoryRoleSettings)."""
from django.test import TestCase
from rest_framework.test import APIClient

from inventory.models import Inventory, InventoryEntry, Piece

from ..models import CustomUser, InventoryRole, InventoryRoleSettings
from ..roles import (
    ACTIONS,
    ROLE_NAMES,
    SPECIAL_ACTIONS,
    access_of,
    add_member,
    inventories_for,
    may,
    members_who_may,
)

# {switch: {action: the lowest role that may do it while the switch is on}}
SWITCHED = {
    "editors_delete": {"delete": "editor"},
    "borrowers_take_stock": {"take_stock": "borrower"},
    "everybody_sees_history": {"history": "viewer", "inventory_history": "viewer"},
    "only_admins_publish": {"publish": "admin"},
}
DEFAULTS = {
    "delete": "admin", "take_stock": "editor", "history": "editor", "inventory_history": "admin", "publish": "editor",
}


class SwitchTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.inventory = Inventory.objects.create(name="Workshop")
        cls.other = Inventory.objects.create(name="Attic")
        cls.users = {}
        for role in InventoryRole:
            user = CustomUser.objects.create_user(username=ROLE_NAMES[role])
            add_member(cls.inventory, user, role)
            add_member(cls.other, user, role)
            cls.users[ROLE_NAMES[role]] = user
        cls.stranger = CustomUser.objects.create_user(username="stranger")
        cls.settings_url = f"/api/inventories/{cls.inventory.pk}/role-settings/"

    @staticmethod
    def client_of(user):
        client = APIClient()
        client.force_login(user)
        return client

    def switch(self, **values):
        InventoryRoleSettings.objects.update_or_create(inventory=self.inventory, defaults=values)


class SwitchTests(SwitchTestCase):
    def check(self, inventory, lowest):
        """Every way to ask gives the same answer."""
        order = list(self.users)
        for name, user in self.users.items():
            overview = access_of(user)[inventory.pk]["actions"]
            for action, role in lowest.items():
                with self.subTest(role=name, action=action):
                    allowed = order.index(name) >= order.index(role)
                    self.assertEqual(may(user, inventory, action), allowed)
                    self.assertEqual(inventory in inventories_for(user, action), allowed)
                    self.assertEqual(user in members_who_may(action, inventory), allowed)
                    self.assertEqual(action in overview, allowed)

    def test_the_defaults_count_without_a_change(self):
        self.assertEqual(set(DEFAULTS), set(SPECIAL_ACTIONS))
        self.check(self.inventory, DEFAULTS)
        self.switch()
        self.check(self.inventory, DEFAULTS)

    def test_a_switch_changes_its_actions_in_its_inventory_only(self):
        for switch, changed in SWITCHED.items():
            with self.subTest(switch=switch):
                self.switch(**{name: name == switch for name in SWITCHED})
                self.check(self.inventory, {**DEFAULTS, **changed})
                self.check(self.other, DEFAULTS)
        self.switch(**dict.fromkeys(SWITCHED, False))
        self.check(self.inventory, DEFAULTS)

    def test_a_role_still_includes_the_lower_ones(self):
        self.switch(**dict.fromkeys(SWITCHED, True))
        for lower, higher in zip(list(self.users.values()), list(self.users.values())[1:], strict=False):
            self.assertLessEqual(
                set(access_of(lower)[self.inventory.pk]["actions"]), set(access_of(higher)[self.inventory.pk]["actions"]),
            )

    def test_the_plain_actions_have_no_switch(self):
        self.switch(**dict.fromkeys(SWITCHED, True))
        self.check(self.inventory, dict(zip(ACTIONS, self.users, strict=True)))


class RoleSettingsApiTests(SwitchTestCase):
    def test_only_admins_read_and_change_them(self):
        for name, user in self.users.items():
            client = self.client_of(user)
            with self.subTest(role=name):
                status = 200 if name == "admin" else 403
                self.assertEqual(client.get(self.settings_url).status_code, status)
                self.assertEqual(
                    client.patch(self.settings_url, {"editors_delete": True}, format="json").status_code, status,
                )
        self.assertEqual(self.client_of(self.stranger).get(self.settings_url).status_code, 404)

    def test_the_defaults_and_a_change(self):
        client = self.client_of(self.users["admin"])
        defaults = {
            "editors_delete": False, "borrowers_take_stock": False, "everybody_sees_history": False,
            "only_admins_publish": False, "new_member_role": "viewer",
        }
        answer = client.get(self.settings_url).json()
        self.assertEqual({key: answer[key] for key in defaults}, defaults)
        self.assertFalse(InventoryRoleSettings.objects.exists())
        answer = client.patch(self.settings_url, {"editors_delete": True, "new_member_role": "editor"}, format="json").json()
        self.assertEqual(
            {key: answer[key] for key in defaults}, {**defaults, "editors_delete": True, "new_member_role": "editor"},
        )
        self.assertTrue(may(self.users["editor"], self.inventory, "delete"))

    def test_nonsense_is_refused(self):
        client = self.client_of(self.users["admin"])
        # Nobody becomes Admin without somebody choosing it for this person.
        for data in ({"new_member_role": "admin"}, {"new_member_role": "borrower"}, {"new_member_role": 40}, {"editors_delete": "perhaps"}):
            with self.subTest(data=data):
                self.assertEqual(client.patch(self.settings_url, data, format="json").status_code, 400)
        self.assertFalse(InventoryRoleSettings.objects.exists())


class TakingStockTests(SwitchTestCase):
    """Borrowers may take pieces, and give back only what they just took."""

    def setUp(self):
        self.article = InventoryEntry.objects.create(
            inventory=self.inventory, type="article", name="Screw", quantity=10, stock_tracking=True,
        )
        self.url = f"/api/entries/{self.article.pk}/stock/"
        self.borrower = self.client_of(self.users["borrower"])
        self.switch(borrowers_take_stock=True)

    def change(self, change, client=None, **more):
        response = (client or self.borrower).post(self.url, {"change": change, **more}, format="json")
        self.article.refresh_from_db()
        return response.status_code, self.article.quantity

    def test_without_the_switch_it_is_for_editors(self):
        self.switch(borrowers_take_stock=False)
        self.assertEqual(self.change(-1), (403, 10))

    def test_a_viewer_takes_nothing(self):
        self.assertEqual(self.change(-1, self.client_of(self.users["viewer"])), (403, 10))

    def test_what_was_just_taken_can_go_back_once(self):
        self.assertEqual(self.change(1), (403, 10))
        self.assertEqual(self.change(-3), (200, 7))
        self.assertEqual(self.change(4), (403, 7))
        self.assertEqual(self.change(2), (200, 9))
        self.assertEqual(self.change(2), (403, 9))
        self.assertEqual(self.change(1), (200, 10))
        self.assertEqual(self.change(1), (403, 10))

    def test_it_is_only_for_the_person_who_took_it(self):
        other = CustomUser.objects.create_user(username="other")
        add_member(self.inventory, other, InventoryRole.BORROWER)
        self.assertEqual(self.change(-2), (200, 8))
        self.assertEqual(self.change(1, self.client_of(other)), (403, 8))

    def test_it_is_only_for_a_while(self):
        from inventory.models import StockTaken

        self.assertEqual(self.change(-2), (200, 8))
        StockTaken.objects.update(taken_at="2026-01-01T00:00Z")
        self.assertEqual(self.change(1), (403, 8))
        # What was taken long ago isn't added to it.
        self.assertEqual(self.change(-1), (200, 7))
        self.assertEqual(self.change(2), (403, 7))
        self.assertEqual(self.change(1), (200, 8))

    def test_a_refused_change_is_not_remembered(self):
        self.assertEqual(self.change(-11), (409, 10))
        self.assertEqual(self.change(1), (403, 10))

    def test_recorded_pieces_stay_with_editors(self):
        InventoryEntry.objects.filter(pk=self.article.pk).update(quantity=3)
        pieces = [Piece.objects.create(entry=self.article, serial_number=f"SN-{number}") for number in range(2)]
        self.assertEqual(self.change(-1, gone=[str(pieces[0].pk)]), (403, 3))
        # One has no serial number, the next would be a recorded one.
        self.assertEqual(self.change(-1), (200, 2))
        self.assertEqual(self.change(-1), (403, 2))
        self.assertEqual(self.change(-1, self.client_of(self.users["editor"])), (200, 1))

    def test_an_editor_is_not_limited(self):
        editor = self.client_of(self.users["editor"])
        self.assertEqual(self.change(5, editor), (200, 15))
        self.assertEqual(self.change(-1, editor), (200, 14))


class SwitchEffectTests(SwitchTestCase):
    """A change counts at once, for the requests that are behind an action."""

    def setUp(self):
        self.area = InventoryEntry.objects.create(inventory=self.inventory, type="area", name="Shed")
        self.article = InventoryEntry.objects.create(inventory=self.inventory, type="article", name="Drill")

    def test_editors_delete_and_move_out(self):
        editor = self.client_of(self.users["editor"])
        url = f"/api/entries/{self.article.pk}/"
        self.assertEqual(editor.delete(url).status_code, 403)
        self.assertEqual(editor.patch(url, {"inventory": str(self.other.pk)}, format="json").status_code, 403)
        self.switch(editors_delete=True)
        InventoryEntry.objects.filter(pk=self.article.pk).update(category=None)
        self.assertEqual(editor.patch(url, {"inventory": str(self.other.pk)}, format="json").status_code, 200)
        # In the other inventory it is still only for Admins.
        self.assertEqual(editor.delete(url).status_code, 403)
        self.assertEqual(editor.delete(f"/api/entries/{self.area.pk}/").status_code, 204)

    def test_viewers_see_the_history(self):
        viewer = self.client_of(self.users["viewer"])
        urls = (f"/api/entries/{self.article.pk}/history/", f"/api/inventories/{self.inventory.pk}/history/")
        for url in urls:
            self.assertEqual(viewer.get(url).status_code, 403)
        self.switch(everybody_sees_history=True)
        for url in urls:
            self.assertEqual(viewer.get(url).status_code, 200)
        # Reading the history doesn't include exporting everything.
        self.assertEqual(viewer.get(f"/api/inventories/{self.inventory.pk}/export/").status_code, 403)

    def test_the_answer_names_the_role_that_is_needed_now(self):
        borrower = self.client_of(self.users["borrower"])
        url = f"/api/entries/{self.article.pk}/"
        self.assertEqual(borrower.delete(url).json()["params"], {"role": "borrower", "required": "admin"})
        self.switch(editors_delete=True)
        self.assertEqual(borrower.delete(url).json()["params"], {"role": "borrower", "required": "editor"})
