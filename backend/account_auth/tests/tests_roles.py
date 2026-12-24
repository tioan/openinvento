"""Roles of the members of an inventory (see account_auth/roles.py)."""
import re
from itertools import pairwise
from pathlib import Path

from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.http import Http404
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from rest_framework.test import APIClient

from inventory.models import Inventory
from openinvento.api_errors import ApiError

from ..models import CustomUser, InventoryRole, Membership
from ..roles import (
    ACTIONS,
    ROLE_NAMES,
    SPECIAL_ACTIONS,
    access_of,
    add_member,
    get_role,
    inventories_for,
    may,
    require,
)
from ..services import inventory_recipients

ALL_ACTIONS = (*ACTIONS, *SPECIAL_ACTIONS)

# What each role may do. The special actions have the levels they have without a setting of the inventory.
ALLOWED = {
    "viewer": {"read"},
    "borrower": {"read", "borrow"},
    "editor": {"read", "borrow", "edit", "take_stock", "history", "publish"},
    "admin": set(ALL_ACTIONS),
}


class RoleTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.inventory = Inventory.objects.create(name="Workshop")
        cls.other = Inventory.objects.create(name="Somewhere else")
        cls.users = {}
        for role in InventoryRole:
            user = CustomUser.objects.create_user(username=ROLE_NAMES[role])
            add_member(cls.inventory, user, role)
            cls.users[ROLE_NAMES[role]] = user
        cls.stranger = CustomUser.objects.create_user(username="stranger")


class RoleTests(RoleTestCase):
    def test_what_each_role_may_do(self):
        for name, user in self.users.items():
            for action in ALL_ACTIONS:
                with self.subTest(role=name, action=action):
                    allowed = action in ALLOWED[name]
                    self.assertEqual(may(user, self.inventory, action), allowed)
                    self.assertEqual(inventories_for(user, action).filter(pk=self.inventory.pk).exists(), allowed)

    def test_a_higher_role_includes_the_lower_ones(self):
        names = [ROLE_NAMES[role] for role in sorted(InventoryRole)]
        self.assertEqual(names, ["viewer", "borrower", "editor", "admin"])
        for lower, higher in pairwise(names):
            self.assertLess(ALLOWED[lower], ALLOWED[higher])

    def test_the_role_only_counts_in_its_inventory(self):
        admin = self.users["admin"]
        add_member(self.other, admin, InventoryRole.VIEWER)
        self.assertEqual(get_role(admin, self.inventory), InventoryRole.ADMIN)
        self.assertEqual(get_role(admin, self.other), InventoryRole.VIEWER)
        self.assertQuerySetEqual(inventories_for(admin, "edit"), [self.inventory])
        self.assertQuerySetEqual(inventories_for(admin).order_by("name"), [self.other, self.inventory])

    def test_a_missing_role_is_refused_with_a_code(self):
        with self.assertRaises(Exception) as caught:
            require(self.users["borrower"], self.inventory, "edit")
        self.assertEqual(caught.exception.status_code, 403)
        self.assertEqual(caught.exception.get_codes(), ApiError.ROLE_INSUFFICIENT.code)
        self.assertEqual(caught.exception.params, {"role": "borrower", "required": "editor"})
        self.assertEqual(require(self.users["editor"], self.inventory, "edit"), InventoryRole.EDITOR)

    def test_somebody_who_is_no_member_gets_a_404(self):
        self.assertIsNone(get_role(self.stranger, self.inventory))
        for action in ALL_ACTIONS:
            with self.subTest(action=action), self.assertRaises(Http404):
                require(self.stranger, self.inventory, action)

    def test_an_instance_administrator_has_no_role_from_that(self):
        CustomUser.objects.filter(pk__in=[self.stranger.pk, self.users["viewer"].pk]).update(is_superuser=True)
        self.stranger.refresh_from_db()
        self.users["viewer"].refresh_from_db()
        self.assertIsNone(get_role(self.stranger, self.inventory))
        self.assertFalse(may(self.users["viewer"], self.inventory, "edit"))

    def test_an_unknown_action_is_a_mistake_in_the_code(self):
        for call in (may, require):
            with self.subTest(call=call.__name__), self.assertRaises(ValueError):
                call(self.users["admin"], self.inventory, "write")
        with self.assertRaises(ValueError):
            inventories_for(self.users["admin"], "write")

    def test_adding_a_member_again_keeps_the_role(self):
        add_member(self.inventory, self.users["viewer"], InventoryRole.ADMIN)
        self.assertEqual(get_role(self.users["viewer"], self.inventory), InventoryRole.VIEWER)

    def test_the_overview_of_a_user(self):
        editor = self.users["editor"]
        add_member(self.other, editor, InventoryRole.VIEWER)
        with self.assertNumQueries(1):
            access = access_of(editor)
        self.assertEqual(access, {
            self.inventory.pk: {
                "role": "editor", "actions": ["read", "borrow", "edit", "take_stock", "history", "publish"],
            },
            self.other.pk: {"role": "viewer", "actions": ["read"]},
        })


class RoleInResponsesTests(RoleTestCase):
    def test_me_and_the_sidebar_name_role_and_actions(self):
        for name, user in self.users.items():
            client = APIClient()
            client.force_login(user)
            with self.subTest(role=name):
                [mine] = client.get("/api/me/").json()["inventories"]
                [shown] = client.get("/api/sidebar/").json()["inventories"]
                self.assertEqual(mine["uuid"], str(self.inventory.uuid))
                for data in (mine, shown):
                    self.assertEqual(data["role"], name)
                    self.assertEqual(set(data["actions"]), ALLOWED[name])

    def test_me_says_nothing_about_inventories_without_a_login(self):
        self.assertNotIn("inventories", APIClient().get("/api/me/").json())

    def test_whoever_creates_an_inventory_is_its_admin(self):
        client = APIClient()
        client.force_login(self.stranger)
        created = client.post("/api/inventories/", {"name": "Mine"}, format="json").json()
        self.assertEqual(created["role"], "admin")
        self.assertEqual(set(created["actions"]), ALLOWED["admin"])
        self.assertEqual(get_role(self.stranger, Inventory.objects.get(uuid=created["uuid"])), InventoryRole.ADMIN)


class MembershipTableTests(TestCase):
    def test_a_version_without_roles_can_still_add_members(self):
        """After a rollback, the previous version writes to the table without knowing the column."""
        user = CustomUser.objects.create_user(username="owner")
        inventory = Inventory.objects.create(name="Workshop")
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO account_auth_customuser_inventories (customuser_id, inventory_id) VALUES (%s, %s)",
                [user.pk, inventory.pk.hex],
            )
        self.assertEqual(get_role(user, inventory), InventoryRole.ADMIN)

    def test_a_user_is_a_member_only_once(self):
        user = CustomUser.objects.create_user(username="owner")
        inventory = Inventory.objects.create(name="Workshop")
        add_member(inventory, user, InventoryRole.VIEWER)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Membership.objects.create(customuser=user, inventory=inventory, role=InventoryRole.ADMIN)


class MembershipMigrationTests(TransactionTestCase):
    before = "0017_history_attachment_names"
    after = "0018_membership_role"

    def migrate(self, name):
        target = [("account_auth", name)]
        executor = MigrationExecutor(connection)
        executor.migrate(target)
        return MigrationExecutor(connection).loader.project_state(target).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    @staticmethod
    def rows():
        with connection.cursor() as cursor:
            cursor.execute("SELECT id, customuser_id, inventory_id FROM account_auth_customuser_inventories ORDER BY id")
            return cursor.fetchall()

    @staticmethod
    def constraints():
        with connection.cursor() as cursor:
            found = connection.introspection.get_constraints(cursor, "account_auth_customuser_inventories")
        return {name: rule for name, rule in found.items() if rule["columns"] != ["role"]}

    def test_members_stay_and_become_admin_in_both_directions(self):
        apps = self.migrate(self.before)
        user_model, inventory_model = apps.get_model("account_auth", "CustomUser"), apps.get_model("inventory", "Inventory")
        inventories = [inventory_model.objects.create(name=name, identifier=name.upper()) for name in ("a", "b")]
        for number in range(3):
            user_model.objects.create(username=f"user{number}").inventories.add(*inventories[: number + 1])
        rows, constraints = self.rows(), self.constraints()
        self.assertEqual(len(rows), 5)

        membership = self.migrate(self.after).get_model("account_auth", "Membership")
        self.assertEqual((self.rows(), self.constraints()), (rows, constraints))
        self.assertEqual(set(membership.objects.values_list("role", flat=True)), {40})

        user_model = self.migrate(self.before).get_model("account_auth", "CustomUser")
        self.assertEqual((self.rows(), self.constraints()), (rows, constraints))
        self.assertEqual(user_model.objects.get(username="user2").inventories.count(), 2)


class NoMemberWithoutARoleTests(SimpleTestCase):
    """The model makes everybody Admin who is added without a role, for the tests. So nothing else may do that."""

    ADDS = re.compile(r"(\.inventories|\.users|\.memberships|Membership\.objects|inventories\.through\.objects)"
                      r"\.(add|set|create|get_or_create|update_or_create|bulk_create)\(")

    def test_only_roles_py_adds_members(self):
        root = Path(settings.BASE_DIR)
        found = [
            f"{path.relative_to(root)}:{number}"
            for path in root.rglob("*.py")
            if not {"tests", "migrations", ".venv"} & set(path.relative_to(root).parts) and path.name != "roles.py"
            for number, line in enumerate(path.read_text().splitlines(), 1) if self.ADDS.search(line)
        ]
        self.assertEqual(found, [], "use add_member() of account_auth/roles.py")


class RecipientTests(TestCase):
    def test_reminders_go_to_members_who_may_edit_and_to_instance_administrators(self):
        inventory = Inventory.objects.create(name="Workshop")
        for role in InventoryRole:
            add_member(inventory, CustomUser.objects.create_user(username=role.name.lower()), role)
        CustomUser.objects.create_user(username="instance", is_superuser=True)
        CustomUser.objects.create_user(username="stranger")
        both = CustomUser.objects.create_user(username="both", is_superuser=True)
        add_member(inventory, both, InventoryRole.VIEWER)
        names = inventory_recipients(inventory).values_list("username", flat=True)
        self.assertEqual(sorted(names), ["admin", "both", "editor", "instance"])
