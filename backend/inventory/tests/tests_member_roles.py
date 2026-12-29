"""Choosing and changing the roles of members, and the last Admin of an inventory."""
from django.test import TestCase
from rest_framework.test import APIClient

from account_auth.models import (
    CustomUser,
    InstanceSettings,
    InventoryRole,
    InventoryRoleSettings,
)
from account_auth.roles import ROLE_NAMES, add_member, get_role
from inventory.models import Inventory, InventoryEntry
from modules.collections.models import Collection
from modules.loans.models import Loan, LoanSettings
from modules.publicpage.models import PublicPage
from modules.purchases.models import PurchaseSettings
from modules.registry import get_available_modules
from modules.sales.models import SalesSettings
from test_support import CREDENTIAL


class MemberTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.inventory = Inventory.objects.create(name="Workshop")
        cls.url = f"/api/inventories/{cls.inventory.pk}/members/"
        cls.users = {name: cls.member(name, role) for role, name in ROLE_NAMES.items()}
        cls.admin, cls.editor, cls.viewer = (cls.users[name] for name in ("admin", "editor", "viewer"))
        cls.stranger = CustomUser.objects.create_user(username="stranger", name="Stranger")

    @classmethod
    def member(cls, name, role):
        user = CustomUser.objects.create_user(username=name, name=name.title())
        add_member(cls.inventory, user, role)
        return user

    @staticmethod
    def as_user(user):
        client = APIClient()
        client.force_login(user)
        return client

    def set_role(self, user, role, by=None):
        return self.as_user(by or self.admin).patch(f"{self.url}{user.uuid}/", {"role": role}, format="json")

    def assertCode(self, response, status, code):
        self.assertEqual((response.status_code, response.json().get("code")), (status, code))


class InvitingTests(MemberTestCase):
    def invite(self, by=None, **data):
        return self.as_user(by or self.admin).post(self.url, {"user_uuid": str(self.stranger.uuid), **data}, format="json")

    def test_without_a_role_the_one_of_the_inventory_counts(self):
        self.assertEqual(self.invite().status_code, 201)
        self.assertEqual(get_role(self.stranger, self.inventory), InventoryRole.VIEWER)
        self.stranger.memberships.all().delete()
        InventoryRoleSettings.objects.create(inventory=self.inventory, new_member_role=InventoryRole.EDITOR)
        self.assertEqual(self.as_user(self.admin).get(self.url).json()["new_member_role"], "editor")
        self.invite()
        self.assertEqual(get_role(self.stranger, self.inventory), InventoryRole.EDITOR)

    def test_every_role_can_be_chosen(self):
        for role, name in ROLE_NAMES.items():
            with self.subTest(role=name):
                self.assertEqual(self.invite(role=name).json()["role"], name)
                self.assertEqual(get_role(self.stranger, self.inventory), role)
                self.stranger.memberships.all().delete()

    def test_an_unknown_role_invites_nobody(self):
        for role in ("owner", 40, None, ["admin"]):
            with self.subTest(role=role):
                self.assertEqual(self.invite(role=role).status_code, 400)
        self.assertIsNone(get_role(self.stranger, self.inventory))

    def test_inviting_a_member_again_does_not_change_the_role(self):
        response = self.as_user(self.admin).post(self.url, {"user_uuid": str(self.viewer.uuid), "role": "admin"}, format="json")
        self.assertEqual(response.json()["role"], "viewer")
        self.assertEqual(get_role(self.viewer, self.inventory), InventoryRole.VIEWER)

    def test_only_admins_invite(self):
        self.assertCode(self.invite(by=self.editor), 403, "role_insufficient")


class ChangingRolesTests(MemberTestCase):
    def test_an_admin_changes_roles(self):
        for role, name in ROLE_NAMES.items():
            with self.subTest(role=name):
                self.assertEqual(self.set_role(self.viewer, name).json()["role"], name)
                self.assertEqual(get_role(self.viewer, self.inventory), role)

    def test_nobody_else_does_not_even_for_themselves(self):
        for name in ("viewer", "borrower", "editor"):
            with self.subTest(role=name):
                self.assertCode(self.set_role(self.users[name], "admin", by=self.users[name]), 403, "role_insufficient")
        self.assertEqual(self.set_role(self.viewer, "admin", by=self.stranger).status_code, 404)

    def test_only_members_have_a_role(self):
        self.assertEqual(self.set_role(self.stranger, "editor").status_code, 404)
        self.assertIsNone(get_role(self.stranger, self.inventory))

    def test_an_unknown_role_is_refused(self):
        for role in ("owner", "", None, 30):
            with self.subTest(role=role):
                self.assertEqual(self.set_role(self.viewer, role).status_code, 400)

    def test_it_counts_at_once(self):
        client = self.as_user(self.editor)
        entries = lambda: client.post(
            "/api/entries/", {"inventory": str(self.inventory.pk), "type": "article", "name": "Drill"}, format="json",
        ).status_code
        self.assertEqual(entries(), 201)
        self.set_role(self.editor, "viewer")
        self.assertEqual(entries(), 403)
        self.set_role(self.editor, "editor")
        self.assertEqual(entries(), 201)


class LastAdminTests(MemberTestCase):
    def remove(self, user, by=None):
        return self.as_user(by or self.admin).delete(f"{self.url}{user.uuid}/")

    def test_the_last_admin_stays_as_long_as_there_are_others(self):
        self.assertCode(self.set_role(self.admin, "editor"), 400, "last_inventory_admin")
        self.assertCode(self.remove(self.admin), 400, "last_inventory_admin")
        self.assertEqual(get_role(self.admin, self.inventory), InventoryRole.ADMIN)
        # To keep the role is no change.
        self.assertEqual(self.set_role(self.admin, "admin").status_code, 200)

    def test_with_a_second_admin_one_can_go(self):
        self.set_role(self.editor, "admin")
        self.assertEqual(self.set_role(self.admin, "viewer").status_code, 200)
        self.assertCode(self.remove(self.editor, by=self.editor), 400, "last_inventory_admin")

    def test_an_account_that_cannot_sign_in_is_no_other_admin(self):
        self.set_role(self.editor, "admin")
        CustomUser.objects.filter(pk=self.editor.pk).update(is_active=False)
        self.assertCode(self.remove(self.admin), 400, "last_inventory_admin")
        # That one can go, because an active Admin stays.
        self.assertEqual(self.remove(self.editor).status_code, 204)

    def test_everybody_else_can_leave(self):
        for user in (self.viewer, self.editor):
            self.assertEqual(self.remove(user, by=user).status_code, 204)

    def test_the_last_member_leaves_and_the_inventory_goes(self):
        for name in ("viewer", "borrower", "editor"):
            self.remove(self.users[name])
        self.assertEqual(self.remove(self.admin).status_code, 204)
        self.assertFalse(Inventory.objects.filter(pk=self.inventory.pk).exists())


class WithoutAdminTests(MemberTestCase):
    """An account can be deleted or deactivated, so there has to be a way back."""

    list_url = "/api/inventories-without-admin/"

    def setUp(self):
        self.instance_admin = CustomUser.objects.create_superuser(username="instance", password=CREDENTIAL)
        self.detail_url = f"{self.list_url}{self.inventory.pk}/"

    def name_admin(self, user, by=None):
        return self.as_user(by or self.instance_admin).post(self.detail_url, {"user": str(user.uuid)}, format="json")

    def listed(self):
        return self.as_user(self.instance_admin).get(self.list_url).json()["inventories"]

    def test_it_lists_inventories_without_an_active_admin(self):
        self.assertEqual(self.listed(), [])
        self.admin.is_active = False
        self.admin.save()
        [found] = self.listed()
        self.assertEqual((found["uuid"], found["name"]), (str(self.inventory.pk), "Workshop"))
        self.assertEqual([member["username"] for member in found["members"]], ["borrower", "editor", "viewer"])
        self.assertEqual(set(found["members"][0]), {"uuid", "username", "name", "role", "role_from_group"})

    def test_one_without_anybody_to_name_is_left_out(self):
        CustomUser.objects.filter(memberships__inventory=self.inventory).update(is_active=False)
        Inventory.objects.create(name="Nobody's")
        self.assertEqual(self.listed(), [])

    def test_a_member_becomes_admin(self):
        self.admin.delete()
        self.assertEqual(self.name_admin(self.editor).status_code, 200)
        self.assertEqual(get_role(self.editor, self.inventory), InventoryRole.ADMIN)
        self.assertEqual(self.listed(), [])

    def test_only_where_it_is_needed_and_only_members(self):
        self.assertCode(self.name_admin(self.editor), 409, "inventory_has_admin")
        self.admin.delete()
        self.assertEqual(self.name_admin(self.stranger).status_code, 404)
        self.assertEqual(self.name_admin(self.instance_admin).status_code, 404)
        self.assertEqual(self.as_user(self.instance_admin).post(self.detail_url, {"user": "x"}, format="json").status_code, 400)

    def test_only_instance_administrators(self):
        self.admin.delete()
        self.assertCode(self.name_admin(self.editor, by=self.editor), 403, "instance_admin_required")
        self.assertCode(self.as_user(self.editor).get(self.list_url), 403, "instance_admin_required")


class ThingsOfMembersTests(MemberTestCase):
    """What an Admin gets to know before they lower a role or remove somebody."""

    def setUp(self):
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = [module.name for module in get_available_modules()]
        settings.save()
        self.article = InventoryEntry.objects.create(inventory=self.inventory, type="article", name="Drill")
        for owner, name in ((self.editor, "Camping"), (self.admin, "Party")):
            Collection.objects.create(
                inventory=self.inventory, name=name, owner=owner, is_public=True, public_token=f"token-{name}",
            )
        Collection.objects.create(inventory=self.inventory, name="Private", owner=self.editor)
        SalesSettings.objects.create(inventory=self.inventory, owner=self.editor, is_public=True, public_token="sale")  # nosec B106
        PurchaseSettings.objects.create(inventory=self.inventory, owner=self.editor, currency="EUR")
        PublicPage.objects.create(entry=self.article)
        Loan.objects.create(entry=self.article, lent_by=self.viewer)
        Loan.objects.create(entry=self.article, lent_by=self.viewer, returned_at="2026-01-01T00:00Z")

    def things(self, by=None):
        members = self.as_user(by or self.admin).get(self.url).json()["members"]
        return {member["username"]: member.get("things") for member in members}

    def test_an_admin_sees_what_depends_on_a_member(self):
        LoanSettings.objects.create(inventory=self.inventory, show_names=True)
        things = self.things()
        self.assertEqual(things["editor"], [
            {"kind": "public_collection", "count": 1, "needs_edit": True},
            {"kind": "public_sales_page", "count": 1, "needs_edit": True},
            {"kind": "purchases", "count": 1, "needs_edit": True},
        ])
        self.assertEqual(things["viewer"], [{"kind": "open_loan", "count": 1, "needs_edit": False}])
        self.assertEqual(things["borrower"], [])

    def test_nobody_learns_who_has_a_loan_where_names_are_hidden(self):
        self.assertEqual(self.things()["viewer"], [])

    def test_only_admins_see_it(self):
        self.assertEqual(set(self.things(by=self.editor).values()), {None})

    def test_a_disabled_module_says_nothing(self):
        InstanceSettings.objects.update(enabled_modules=["collections"])
        self.assertEqual([thing["kind"] for thing in self.things()["editor"]], ["public_collection"])

    def test_the_settings_list_what_somebody_below_admin_made_public(self):
        """It stays public when only Admins may publish from now on."""
        answer = self.as_user(self.admin).get(f"/api/inventories/{self.inventory.pk}/role-settings/").json()
        self.assertEqual(answer["public"], [
            {
                "kind": "public_collection", "name": "Camping", "owner": "Editor",
                "path": f"/app/collections/{Collection.objects.get(name='Camping').pk}",
            },
            {"kind": "public_page", "name": "Drill", "owner": None, "path": f"/app/articles/{self.article.pk}"},
            {"kind": "public_sales_page", "name": "", "owner": "Editor", "path": "/app/inventory-settings/sales"},
        ])
        self.assertEqual(answer["public_count"], 3)

    def test_what_a_former_member_owned_is_not_public(self):
        self.as_user(self.admin).delete(f"{self.url}{self.editor.uuid}/")
        answer = self.as_user(self.admin).get(f"/api/inventories/{self.inventory.pk}/role-settings/").json()
        self.assertEqual([thing["kind"] for thing in answer["public"]], ["public_page"])
